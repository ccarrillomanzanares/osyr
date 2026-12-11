// osyr-call-rtc: 1:1 video, see video.hpp.
#include "video.hpp"
#include "rtp.hpp"

#include <openssl/rand.h>
#include <vpx/vp8cx.h>
#include <vpx/vp8dx.h>
#include <vpx/vpx_decoder.h>
#include <vpx/vpx_encoder.h>

#include <fcntl.h>
#include <poll.h>
#include <sys/stat.h>
#include <unistd.h>

#include <cerrno>
#include <cstring>

namespace osyr {

static constexpr double RECV_OFF_MS = 3000;     // no opened frame for this long: the other side's track is off
static constexpr double KEY_ASK_MS = 300;       // at most one key-frame request per track this often
static constexpr size_t DECODE_QUEUE = 4;       // opened frames waiting for the decoder
static constexpr int DECODE_FAILS = 5;          // in a row: video_error decoder, the track is given up
static constexpr int CAM_W = 640, CAM_H = 360;

const char *video_track_name(int t) { return t == VIDEO_CAMERA ? "camera" : "screen"; }

static bool size_ok(long w, long h) {
    return w > 0 && h > 0 && w % 2 == 0 && h % 2 == 0 && w <= VIDEO_MAX_W && h <= VIDEO_MAX_H;
}

// ---------- view output ----------

ViewOut::ViewOut(int fd) : fd_(fd) {
    int fl = fcntl(fd_, F_GETFL);
    if (fl >= 0) fcntl(fd_, F_SETFL, fl | O_NONBLOCK);
    th_ = std::thread(&ViewOut::loop, this);
}

ViewOut::~ViewOut() {
    { std::lock_guard<std::mutex> l(m_); stop_ = true; }
    cv_.notify_all();
    if (th_.joinable()) th_.join();
}

void ViewOut::put(int t, Image &&img) {
    if (t < 1 || t > 2) return;
    { std::lock_guard<std::mutex> l(m_);
      if (full_[t]) lost++;
      slot_[t] = std::move(img);
      full_[t] = true; }
    cv_.notify_all();
}

void ViewOut::loop() {
    int next = 1;
    bool broken = false;
    while (true) {
        Image img;
        int t = 0;
        {
            std::unique_lock<std::mutex> l(m_);
            cv_.wait(l, [&] { return stop_ || full_[1] || full_[2]; });
            if (stop_) return;
            t = full_[next] ? next : 3 - next;   // the tracks take turns
            next = 3 - t;
            img = std::move(slot_[t]);
            full_[t] = false;
        }
        if (broken) { lost++; continue; }
        Bytes out(9 + img.data.size());
        out[0] = (uint8_t)t;
        for (int i = 0; i < 4; i++) { out[1 + i] = (uint8_t)(img.w >> (8 * i)); out[5 + i] = (uint8_t)(img.h >> (8 * i)); }
        std::memcpy(out.data() + 9, img.data.data(), img.data.size());
        size_t o = 0;
        // once a picture is begun it is written whole (the reader's framing); only this thread waits for the reader
        while (o < out.size()) {
            struct pollfd p = {fd_, POLLOUT, 0};
            int r = poll(&p, 1, 200);
            { std::lock_guard<std::mutex> l(m_); if (stop_) return; }
            if (r <= 0) continue;
            if (p.revents & (POLLERR | POLLHUP | POLLNVAL)) { broken = true; break; }
            ssize_t w = ::write(fd_, out.data() + o, out.size() - o);
            if (w < 0 && (errno == EAGAIN || errno == EINTR)) continue;
            if (w <= 0) { broken = true; break; }
            o += (size_t)w;
        }
        if (o == out.size()) written++; else lost++;
    }
}

// ---------- sources ----------

class FrameSource {
public:
    virtual ~FrameSource() = default;
    virtual std::shared_ptr<const Image> get() = 0;   // the newest frame, or null before the first one
    virtual bool failed() const { return false; }
};

// Raw I420 frames from an inherited fd: u32le width, u32le height, w*h*3/2 bytes. The fd stays open when the
// track is turned off; the reader stops at a frame boundary (so a later "on" with the same fd reads on).
class FdSource : public FrameSource {
public:
    explicit FdSource(int fd) : fd_(fd) { th_ = std::thread(&FdSource::loop, this); }
    ~FdSource() override { stop_ = true; if (th_.joinable()) th_.join(); }
    std::shared_ptr<const Image> get() override { std::lock_guard<std::mutex> l(m_); return latest_; }
    bool failed() const override { return failed_; }

private:
    enum Got { GOT, STOPPED, FAILED };
    Got read_full(uint8_t *buf, size_t n, bool boundary) {
        size_t o = 0;
        int idle = 0;
        while (o < n) {
            if (stop_ && o == 0 && boundary) return STOPPED;
            if (stop_ && idle >= 1000) return FAILED;   // a frame begun but not finished while stopping
            struct pollfd p = {fd_, POLLIN, 0};
            int r = poll(&p, 1, 100);
            if (r == 0) { if (stop_) idle += 100; continue; }
            if (r < 0) { if (errno == EINTR) continue; return FAILED; }
            ssize_t k = ::read(fd_, buf + o, n - o);
            if (k == 0) return FAILED;   // end of the source
            if (k < 0) { if (errno == EINTR || errno == EAGAIN) continue; return FAILED; }
            o += (size_t)k;
            boundary = false;
        }
        return GOT;
    }
    void loop() {
        while (!stop_) {
            uint8_t h[8];
            Got g = read_full(h, 8, true);
            if (g == STOPPED) return;
            if (g == FAILED) { failed_ = true; return; }
            uint32_t w = (uint32_t)h[0] | (uint32_t)h[1] << 8 | (uint32_t)h[2] << 16 | (uint32_t)h[3] << 24;
            uint32_t hh = (uint32_t)h[4] | (uint32_t)h[5] << 8 | (uint32_t)h[6] << 16 | (uint32_t)h[7] << 24;
            if (!size_ok(w, hh)) { failed_ = true; return; }
            auto img = std::make_shared<Image>();
            img->w = (int)w;
            img->h = (int)hh;
            img->data.resize((size_t)w * hh * 3 / 2);
            if (read_full(img->data.data(), img->data.size(), false) != GOT) { failed_ = true; return; }
            std::lock_guard<std::mutex> l(m_);
            latest_ = img;
        }
    }
    int fd_;
    std::thread th_;
    std::mutex m_;
    std::shared_ptr<const Image> latest_;
    std::atomic<bool> stop_{false}, failed_{false};
};

#ifdef OSYR_RTC_TEST_HOOKS
// Test builds only: a flat colour (BT.601 studio range) with a small grey square that moves.
class TestSource : public FrameSource {
public:
    TestSource(int r, int g, int b, int w, int h) : w_(w), h_(h) {
        y_ = (uint8_t)(16 + (65.481 * r + 128.553 * g + 24.966 * b) / 255 + 0.5);
        u_ = (uint8_t)(128 + (-37.797 * r - 74.203 * g + 112.0 * b) / 255 + 0.5);
        v_ = (uint8_t)(128 + (112.0 * r - 93.786 * g - 18.214 * b) / 255 + 0.5);
    }
    std::shared_ptr<const Image> get() override {
        auto img = std::make_shared<Image>();
        img->w = w_;
        img->h = h_;
        size_t ys = (size_t)w_ * h_, cs = ys / 4;
        img->data.assign(ys, y_);
        img->data.resize(ys + cs, u_);
        img->data.resize(ys + 2 * cs, v_);
        int s = 16, x0 = (n_ * 4) % (w_ - s), y0 = (n_ * 2) % (h_ - s);
        n_++;
        for (int y = y0; y < y0 + s; y++) std::memset(img->data.data() + (size_t)y * w_ + x0, 128, (size_t)s);
        return img;
    }

private:
    int w_, h_, n_ = 0;
    uint8_t y_, u_, v_;
};
#endif

static std::unique_ptr<FrameSource> make_source(int t, const std::string &s, std::string &detail) {
    if (s.rfind("fd:", 0) == 0) {
        std::string num = s.substr(3);
        if (num.empty() || num.size() > 6 || num.find_first_not_of("0123456789") != std::string::npos) {
            detail = "fd number";
            return nullptr;
        }
        int fd = std::stoi(num);
        struct stat st;
        if (fd < 3 || fcntl(fd, F_GETFD) < 0 || fstat(fd, &st) != 0) { detail = "fd not open"; return nullptr; }
        return std::make_unique<FdSource>(fd);
    }
#ifdef OSYR_RTC_TEST_HOOKS
    if (s.rfind("test:", 0) == 0 && s.size() == 11 && s.find_first_not_of("0123456789abcdefABCDEF", 5) == std::string::npos) {
        unsigned long c = std::stoul(s.substr(5), nullptr, 16);
        return std::make_unique<TestSource>((int)(c >> 16) & 255, (int)(c >> 8) & 255, (int)c & 255,
                                            t == VIDEO_CAMERA ? CAM_W : 1280, t == VIDEO_CAMERA ? CAM_H : 720);
    }
#else
    (void)t;
#endif
    detail = "unknown source";
    return nullptr;
}

// nearest pixel, I420 to I420 of another size (the camera is always sent at 640x360)
static void scale_i420(const Image &in, Image &out, int w, int h) {
    out.w = w;
    out.h = h;
    out.data.resize((size_t)w * h * 3 / 2);
    auto plane = [](const uint8_t *src, int sw, int sh, uint8_t *dst, int dw, int dh) {
        for (int y = 0; y < dh; y++) {
            const uint8_t *row = src + (size_t)(y * sh / dh) * sw;
            for (int x = 0; x < dw; x++) dst[(size_t)y * dw + x] = row[x * sw / dw];
        }
    };
    const uint8_t *s = in.data.data();
    uint8_t *d = out.data.data();
    size_t sy = (size_t)in.w * in.h, dy = (size_t)w * h;
    plane(s, in.w, in.h, d, w, h);
    plane(s + sy, in.w / 2, in.h / 2, d + dy, w / 2, h / 2);
    plane(s + sy + sy / 4, in.w / 2, in.h / 2, d + dy + dy / 4, w / 2, h / 2);
}

// ---------- VP8 encoder ----------

class Vp8Encoder {
public:
    ~Vp8Encoder() { close(); }
    void close() { if (ok_) vpx_codec_destroy(&ctx_); ok_ = false; }
    bool ready(int w, int h) const { return ok_ && w == w_ && h == h_; }
    bool init(int w, int h, int fps, int kbps, bool screen) {
        close();
        vpx_codec_enc_cfg_t c;
        if (vpx_codec_enc_config_default(vpx_codec_vp8_cx(), &c, 0) != VPX_CODEC_OK) return false;
        c.g_w = (unsigned)w;
        c.g_h = (unsigned)h;
        c.g_timebase.num = 1;
        c.g_timebase.den = fps;
        c.g_threads = screen ? 2 : 1;
        c.g_pass = VPX_RC_ONE_PASS;
        c.g_lag_in_frames = 0;
        c.g_error_resilient = VPX_ERROR_RESILIENT_DEFAULT;
        c.rc_end_usage = VPX_CBR;               // plan 5.3: sizes say less
        c.rc_target_bitrate = (unsigned)kbps;
        c.rc_dropframe_thresh = 0;              // a fixed frame rate: never skip a frame
        c.rc_min_quantizer = 4;
        c.rc_max_quantizer = 56;
        c.rc_undershoot_pct = 100;
        c.rc_overshoot_pct = 15;
        c.rc_buf_initial_sz = 500;
        c.rc_buf_optimal_sz = 600;
        c.rc_buf_sz = 1000;
        c.kf_mode = VPX_KF_AUTO;
        c.kf_min_dist = 0;
        c.kf_max_dist = (unsigned)fps * 10;    // a key frame every 10 s (and on request)
        if (vpx_codec_enc_init(&ctx_, vpx_codec_vp8_cx(), &c, 0) != VPX_CODEC_OK) return false;
        ok_ = true;
        vpx_codec_control(&ctx_, VP8E_SET_CPUUSED, screen ? 10 : 8);
        vpx_codec_control(&ctx_, VP8E_SET_NOISE_SENSITIVITY, 0);
        vpx_codec_control(&ctx_, VP8E_SET_STATIC_THRESHOLD, screen ? 100 : 1);
        vpx_codec_control(&ctx_, VP8E_SET_SCREEN_CONTENT_MODE, screen ? 1 : 0);
        w_ = w;
        h_ = h;
        pts_ = 0;
        return true;
    }
    // out: (frame, key) pairs
    bool encode(const Image &img, bool force_key, std::vector<std::pair<Bytes, bool>> &out) {
        out.clear();
        vpx_image_t raw;
        if (!vpx_img_wrap(&raw, VPX_IMG_FMT_I420, (unsigned)img.w, (unsigned)img.h, 1,
                          const_cast<unsigned char *>(img.data.data())))
            return false;
        if (vpx_codec_encode(&ctx_, &raw, pts_++, 1, force_key ? VPX_EFLAG_FORCE_KF : 0, VPX_DL_REALTIME) != VPX_CODEC_OK)
            return false;
        vpx_codec_iter_t it = nullptr;
        const vpx_codec_cx_pkt_t *p;
        while ((p = vpx_codec_get_cx_data(&ctx_, &it))) {
            if (p->kind != VPX_CODEC_CX_FRAME_PKT) continue;
            auto *b = static_cast<const uint8_t *>(p->data.frame.buf);
            out.emplace_back(Bytes(b, b + p->data.frame.sz), (p->data.frame.flags & VPX_FRAME_IS_KEY) != 0);
        }
        return true;
    }

private:
    vpx_codec_ctx_t ctx_;
    bool ok_ = false;
    int w_ = 0, h_ = 0;
    vpx_codec_pts_t pts_ = 0;
};

// ---------- sending ----------

VideoSend::VideoSend(int t, std::unique_ptr<VideoSealer> sealer, TrackFn track, MayFn may)
    : t_(t), fps_(t == VIDEO_CAMERA ? 15 : 5), kbps_(t == VIDEO_CAMERA ? 300 : 800), sealer_(std::move(sealer)),
      track_(std::move(track)), may_(std::move(may)) {
    ctr_ = sealer_->counter();
}

VideoSend::~VideoSend() { off(); }

bool VideoSend::on(const std::string &source, std::string &detail) {
    auto src = make_source(t_, source, detail);
    if (!src) return false;
    off();
    running_ = true;
    force_key_ = true;
    said_on_ = false;
    th_ = std::thread(&VideoSend::loop, this, std::move(src));
    return true;
}

void VideoSend::off() {
    bool was = running_.exchange(false);
    if (th_.joinable()) th_.join();
    if (was && said_on_.exchange(false))
        emit({{"ev", "video"}, {"track", video_track_name(t_)}, {"dir", "send"}, {"on", false}});
}

void VideoSend::fail(const char *why) {
    emit({{"ev", "video_error"}, {"track", video_track_name(t_)}, {"why", why}});
    if (said_on_.exchange(false)) emit({{"ev", "video"}, {"track", video_track_name(t_)}, {"dir", "send"}, {"on", false}});
    running_ = false;   // (the thread ends; off() joins it)
}

void VideoSend::loop(std::unique_ptr<FrameSource> src) {
    Vp8Encoder enc;
    Image scaled;
    std::vector<std::pair<Bytes, bool>> frames;
    Bytes sealed;
    uint32_t ts;
    if (RAND_bytes(reinterpret_cast<unsigned char *>(&ts), sizeof ts) != 1) return fail("encoder");
    const auto period = std::chrono::microseconds(1000000 / fps_);
    auto next = Clock::now();
    while (running_) {
        next += period;
        auto now = Clock::now();
        if (next < now - std::chrono::seconds(1)) next = now;   // (after a stall: no burst to catch up)
        std::this_thread::sleep_until(next);
        if (!running_) break;
        if (src->failed()) return fail("source");
        auto img = src->get();   // the newest, or the last one again (a fixed frame rate)
        ts += 90000 / (uint32_t)fps_;
        if (!img) continue;
        const Image *in = img.get();
        if (t_ == VIDEO_CAMERA && (in->w != CAM_W || in->h != CAM_H)) {
            scale_i420(*in, scaled, CAM_W, CAM_H);
            in = &scaled;
        }
        std::shared_ptr<rtc::Track> tr = track_();
        auto dir = tr ? tr->direction() : rtc::Description::Direction::Inactive;
        if (!tr || !tr->isOpen() || !may_() ||
            (dir != rtc::Description::Direction::SendRecv && dir != rtc::Description::Direction::SendOnly)) {
            force_key_ = true;   // (the next leg, or the guard, starts with a key frame)
            continue;
        }
        if (!enc.ready(in->w, in->h) && !enc.init(in->w, in->h, fps_, kbps_, t_ == VIDEO_SCREEN)) return fail("encoder");
        if (!enc.encode(*in, force_key_.exchange(false), frames)) return fail("encoder");
        for (auto &f : frames) {
            if (!sealer_->seal(f.first.data(), f.first.size(), sealed)) { seal_fail_++; continue; }   // never unsealed
            ctr_ = sealer_->counter();
            uint64_t kid, c;
            size_t hl;
            uint64_t body = sealed.size() - (f.second ? 10 : 3);
            if (parse_video_header(sealed.data() + (f.second ? 10 : 3), body, 5, kid, c, hl)) body -= hl;
            try {
                tr->sendFrame(reinterpret_cast<const rtc::byte *>(sealed.data()), sealed.size(), rtc::FrameInfo(ts));
            } catch (const std::exception &) { continue; /* closing */ }
            sent_++;
            if (f.second) keyframes_++;
            if (body < size_min_) size_min_ = body;
            if (body > size_max_) size_max_ = body;
            if (!said_on_.exchange(true))
                emit({{"ev", "video"}, {"track", video_track_name(t_)}, {"dir", "send"}, {"on", true}});
        }
    }
}

json VideoSend::stats() const {
    return {{"sent", (uint64_t)sent_}, {"keyframes", (uint64_t)keyframes_},
            {"sizes_min", sent_ ? (uint64_t)size_min_ : 0}, {"sizes_max", (uint64_t)size_max_},
            {"ctr", (uint64_t)ctr_}, {"seal_fail", (uint64_t)seal_fail_}, {"sending", (bool)running_}};
}

// ---------- receiving ----------

VideoRecv::VideoRecv(int t, VideoOpener *opener, std::mutex *open_m, ViewOut *view)
    : t_(t), opener_(opener), open_m_(open_m), view_(view) {
    th_ = std::thread(&VideoRecv::decode_loop, this);
}

VideoRecv::~VideoRecv() {
    { std::lock_guard<std::mutex> l(m_); stop_ = true; }
    cv_.notify_all();
    if (th_.joinable()) th_.join();
}

void VideoRecv::set_track(std::shared_ptr<rtc::Track> tr, int pt) {
    std::lock_guard<std::mutex> l(m_);
    track_ = tr;
    pt_ = pt;
    reasm_.reset();
    need_key_ = true;
}

void VideoRecv::ask_key(double now) {
    std::shared_ptr<rtc::Track> tr;
    {
        std::lock_guard<std::mutex> l(m_);
        if (now - last_key_ask_ < KEY_ASK_MS) return;
        last_key_ask_ = now;
        tr = track_.lock();
    }
    if (tr) try { tr->requestKeyframe(); } catch (const std::exception &) {}
}

void VideoRecv::on_rtp(const uint8_t *b, size_t n) {
    if (dead_) return;
    double now = now_ms();
    std::vector<Bytes> done;
    bool loss;
    {
        std::lock_guard<std::mutex> l(m_);
        RtpInfo r;
        if (!rtp_payload(b, n, pt_, r)) return;
        reasm_.push(r.seq, r.ts, (b[1] & 0x80) != 0, b + r.off, r.end - r.off, now, done);
        loss = reasm_.take_loss();
    }
    for (auto &sealed : done) {
        rx_frames_++;
        Bytes frame;
        int t = 0;
        bool ok;
        {
            std::lock_guard<std::mutex> l(*open_m_);
            ok = opener_->open(sealed.data(), sealed.size(), frame, t);
        }
        if (!ok || t != t_) { dropped_++; wipe(frame); continue; }   // (a frame of the other track here: dropped)
        opened_++;
        last_open_ = now;
        if (!on_.exchange(true)) emit({{"ev", "video"}, {"track", video_track_name(t_)}, {"dir", "recv"}, {"on", true}});
        {
            std::lock_guard<std::mutex> l(m_);
            if (queue_.size() >= DECODE_QUEUE) {   // the decoder cannot keep up: start again at a key frame
                dropped_ += queue_.size();
                queue_.clear();
                need_key_ = true;
                loss = true;
            }
            queue_.push_back(std::move(frame));
        }
        cv_.notify_all();
    }
    if (loss) { need_key_ = true; ask_key(now); }
}

void VideoRecv::tick(double now) {
    if (on_ && now - last_open_ > RECV_OFF_MS && on_.exchange(false))
        emit({{"ev", "video"}, {"track", video_track_name(t_)}, {"dir", "recv"}, {"on", false}});
}

void VideoRecv::decode_loop() {
    vpx_codec_ctx_t dec;
    bool have = false;
    int fails = 0;
    auto init = [&]() {
        if (have) vpx_codec_destroy(&dec);
        vpx_codec_dec_cfg_t c = {1, 0, 0};
        have = vpx_codec_dec_init(&dec, vpx_codec_vp8_dx(), &c, 0) == VPX_CODEC_OK;
        return have;
    };
    while (true) {
        Bytes f;
        {
            std::unique_lock<std::mutex> l(m_);
            cv_.wait(l, [&] { return stop_ || !queue_.empty(); });
            if (stop_) break;
            f = std::move(queue_.front());
            queue_.pop_front();
        }
        if (dead_) continue;
        bool key = vp8_is_key(f.data(), f.size());
        if (key) {   // the picture size, before libvpx sees it (RFC 6386 9.1): within the limits, or dropped
            long w = f.size() >= 10 ? ((f[6] | f[7] << 8) & 0x3fff) : 0, h = f.size() >= 10 ? ((f[8] | f[9] << 8) & 0x3fff) : 0;
            if (f.size() < 10 || f[3] != 0x9d || f[4] != 0x01 || f[5] != 0x2a || w < 1 || h < 1 ||
                w > VIDEO_MAX_W || h > VIDEO_MAX_H || w * h > (long)VIDEO_MAX_W * VIDEO_MAX_H) {
                dropped_++;
                continue;
            }
        }
        if (need_key_ && !key) { dropped_++; ask_key(now_ms()); continue; }
        if (!have && !init()) { dropped_++; continue; }
        if (vpx_codec_decode(&dec, f.data(), (unsigned)f.size(), nullptr, 0) != VPX_CODEC_OK) {
            dropped_++;
            need_key_ = true;
            init();
            ask_key(now_ms());
            if (++fails >= DECODE_FAILS) {
                dead_ = true;
                emit({{"ev", "video_error"}, {"track", video_track_name(t_)}, {"why", "decoder"}});
                if (on_.exchange(false)) emit({{"ev", "video"}, {"track", video_track_name(t_)}, {"dir", "recv"}, {"on", false}});
            }
            continue;
        }
        fails = 0;
        if (key) { need_key_ = false; rx_keys_++; }
        vpx_codec_iter_t it = nullptr;
        vpx_image_t *img;
        while ((img = vpx_codec_get_frame(&dec, &it))) {
            if (img->fmt != VPX_IMG_FMT_I420 || img->d_w < 2 || img->d_h < 2 || img->d_w > (unsigned)VIDEO_MAX_W ||
                img->d_h > (unsigned)VIDEO_MAX_H)
                continue;
            decoded_++;
            int w = (int)img->d_w & ~1, h = (int)img->d_h & ~1;
            rx_w_ = w;
            rx_h_ = h;
            bool test = false;
#ifdef OSYR_RTC_TEST_HOOKS
            test = true;
#endif
            if (!view_ && !test) continue;
            Image out;
            out.w = w;
            out.h = h;
            out.data.resize((size_t)w * h * 3 / 2);
            uint8_t *d = out.data.data();
            for (int p = 0; p < 3; p++) {
                int pw = p ? w / 2 : w, ph = p ? h / 2 : h;
                for (int y = 0; y < ph; y++, d += pw) std::memcpy(d, img->planes[p] + (size_t)y * img->stride[p], (size_t)pw);
            }
#ifdef OSYR_RTC_TEST_HOOKS
            size_t ys = (size_t)w * h, cs = ys / 4;
            uint64_t sum[3] = {0, 0, 0};
            for (size_t i = 0; i < ys; i++) sum[0] += out.data[i];
            for (size_t i = 0; i < cs; i++) { sum[1] += out.data[ys + i]; sum[2] += out.data[ys + cs + i]; }
            yuv_[0] = (int)(sum[0] / ys);
            yuv_[1] = (int)(sum[1] / cs);
            yuv_[2] = (int)(sum[2] / cs);
#endif
            if (view_) view_->put(t_, std::move(out));
        }
    }
    if (have) vpx_codec_destroy(&dec);
}

json VideoRecv::stats() const {
    Vp8Stats rs;
    { std::lock_guard<std::mutex> l(m_); rs = reasm_.stats; }
    VideoDrops d;
    { std::lock_guard<std::mutex> l(*open_m_); d = opener_->dropped[t_]; }
    json j = {{"rx_frames", (uint64_t)rx_frames_}, {"opened", (uint64_t)opened_},
              {"dropped", (uint64_t)dropped_ + rs.incomplete}, {"decoded", (uint64_t)decoded_},
              {"rx_keyframes", (uint64_t)rx_keys_}, {"rx_size", {(int)rx_w_, (int)rx_h_}},
              {"rx_packets", rs.packets}, {"incomplete", rs.incomplete},
              {"drops", {{"bad", d.bad}, {"replay", d.replay}, {"old", d.old}, {"nokey", d.nokey}}},
              {"receiving", (bool)on_}};
#ifdef OSYR_RTC_TEST_HOOKS
    j["rx_yuv"] = {(int)yuv_[0], (int)yuv_[1], (int)yuv_[2]};
#endif
    return j;
}

// ---------- libdatachannel handlers ----------

namespace {

// RtpPacketizer with RFC 7741 payloads of the SEALED frame (libdatachannel 0.23.2 has no VP8 packetizer)
class SealedVp8Packetizer : public rtc::RtpPacketizer {
public:
    using rtc::RtpPacketizer::RtpPacketizer;

protected:
    std::vector<rtc::binary> fragment(rtc::binary data) override {
        std::vector<rtc::binary> out;
        for (auto &p : vp8_packetize(reinterpret_cast<const uint8_t *>(data.data()), data.size(), pid_++)) {
            auto *b = reinterpret_cast<const rtc::byte *>(p.data());
            out.emplace_back(b, b + p.size());
        }
        return out;
    }

private:
    uint16_t pid_ = 0;
};

// PLI (206/1), FIR (206/4) and the old FIR (196) -> a key frame. (libdatachannel's PliHandler would also read RTP
// packets as RTCP headers, so a payload type and marker could pass for a PLI: only Control messages here.)
class KeyRequestHandler : public rtc::MediaHandler {
public:
    explicit KeyRequestHandler(std::function<void()> cb) : cb_(std::move(cb)) {}
    void incoming(rtc::message_vector &messages, const rtc::message_callback &) override {
        for (const auto &m : messages) {
            if (m->type != rtc::Message::Control) continue;
            auto *b = reinterpret_cast<const uint8_t *>(m->data());
            size_t n = m->size(), o = 0;
            while (n - o >= 4) {
                size_t len = 4 * ((size_t)(b[o + 2] << 8 | b[o + 3]) + 1);
                if (len > n - o) break;
                uint8_t pt = b[o + 1], fmt = b[o] & 0x1f;
                if ((pt == 206 && (fmt == 1 || fmt == 4)) || pt == 196) { cb_(); break; }
                o += len;
            }
        }
    }

private:
    std::function<void()> cb_;
};

// A gap in the other side's sequence numbers: one generic NACK (RFC 4585 6.2.1) for up to 64 missing packets
// (more: the key-frame request after the lost frame does the rest).
class NackRequester : public rtc::MediaHandler {
public:
    explicit NackRequester(uint32_t ssrc) : ssrc_(ssrc) {}
    void incoming(rtc::message_vector &messages, const rtc::message_callback &send) override {
        for (const auto &m : messages) {
            if (m->type != rtc::Message::Binary || m->size() < 12) continue;
            auto *b = reinterpret_cast<const uint8_t *>(m->data());
            if ((b[0] >> 6) != 2) continue;
            uint16_t seq = (uint16_t)(b[2] << 8 | b[3]);
            uint32_t media = (uint32_t)b[8] << 24 | (uint32_t)b[9] << 16 | (uint32_t)b[10] << 8 | b[11];
            if (!started_ || media != media_) { started_ = true; media_ = media; high_ = seq; continue; }
            int16_t d = (int16_t)(uint16_t)(seq - high_);
            if (d <= 0) continue;
            if (d > 1 && d <= 65) send_nack(send, (uint16_t)(high_ + 1), d - 1);
            high_ = seq;
        }
    }

private:
    void send_nack(const rtc::message_callback &send, uint16_t first, int count) {
        std::vector<std::pair<uint16_t, uint16_t>> fci;
        for (int i = 0; i < count; i++) {
            uint16_t s = (uint16_t)(first + i);
            if (!fci.empty() && (uint16_t)(s - fci.back().first) <= 16) fci.back().second |= (uint16_t)(1u << ((uint16_t)(s - fci.back().first) - 1));
            else fci.emplace_back(s, 0);
        }
        size_t n = 12 + 4 * fci.size();
        auto msg = rtc::make_message(n, rtc::Message::Control);
        auto *p = reinterpret_cast<uint8_t *>(msg->data());
        p[0] = 0x81;   // V=2, FMT=1
        p[1] = 205;    // RTPFB
        p[2] = (uint8_t)((n / 4 - 1) >> 8);
        p[3] = (uint8_t)(n / 4 - 1);
        for (int i = 0; i < 4; i++) { p[4 + i] = (uint8_t)(ssrc_ >> (24 - 8 * i)); p[8 + i] = (uint8_t)(media_ >> (24 - 8 * i)); }
        for (size_t i = 0; i < fci.size(); i++) {
            p[12 + 4 * i] = (uint8_t)(fci[i].first >> 8);
            p[13 + 4 * i] = (uint8_t)fci[i].first;
            p[14 + 4 * i] = (uint8_t)(fci[i].second >> 8);
            p[15 + 4 * i] = (uint8_t)fci[i].second;
        }
        send(msg);
    }
    uint32_t ssrc_, media_ = 0;
    uint16_t high_ = 0;
    bool started_ = false;
};

}  // namespace

std::shared_ptr<rtc::MediaHandler> video_handlers(uint32_t ssrc, int pt, std::function<void()> on_key_request) {
    auto cfg = std::make_shared<rtc::RtpPacketizationConfig>(ssrc, "osyr-call", (uint8_t)pt, rtc::RtpPacketizer::VideoClockRate);
    auto pack = std::make_shared<SealedVp8Packetizer>(cfg);
    // (incoming runs from the last handler to the first: RTCP is read before RtcpReceivingSession drops it)
    pack->addToChain(std::make_shared<NackRequester>(ssrc));
    pack->addToChain(std::make_shared<rtc::RtcpReceivingSession>());
    pack->addToChain(std::make_shared<rtc::RtcpSrReporter>(cfg));
    pack->addToChain(std::make_shared<rtc::RtcpNackResponder>());
    pack->addToChain(std::make_shared<KeyRequestHandler>(std::move(on_key_request)));
    return pack;
}

}  // namespace osyr
