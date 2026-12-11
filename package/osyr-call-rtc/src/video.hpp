// osyr-call-rtc: 1:1 video (docs/VIDEO-CALLS-PLAN.md 5, 8.2): camera and screen tracks of a private call.
//
//   send   a source (raw I420 frames from an inherited fd, or a test pattern in test builds) at a FIXED frame rate
//          (no new frame: the last one again) -> libvpx VP8 realtime, CBR, error resilient, no frame dropping, a key
//          frame every 10 s and on PLI/FIR -> sealed whole (videocrypt) -> VP8 RTP packets (vp8rtp)
//   recv   RTP -> reassembled sealed frame (bounded, vp8rtp) -> opened (authenticated) -> only then libvpx decodes
//          it -> the picture to --view-fd if given (non-blocking: a slow reader loses frames, never the network)
//
// Camera: 640x360 at 15 fps, 300 kbit/s (another source size is scaled to it, nearest pixel). Screen: the source's
// own size (at most 1920x1080) at 5 fps, 800 kbit/s. A frame is sent only on an open track after the voice guard.
#pragma once

#include "io.hpp"
#include "videocrypt.hpp"
#include "vp8rtp.hpp"

#include <rtc/rtc.hpp>

#include <atomic>
#include <condition_variable>
#include <deque>
#include <functional>
#include <memory>
#include <mutex>
#include <string>
#include <thread>

namespace osyr {

struct Image {
    int w = 0, h = 0;
    Bytes data;  // I420: w*h Y, then (w/2)*(h/2) U and V
};

constexpr int VIDEO_MAX_W = 1920, VIDEO_MAX_H = 1080;
const char *video_track_name(int t);   // 1 camera, 2 screen

// The decoded pictures, to the viewer's fd: u8 track, u32le width, u32le height, I420. One writer thread; at most
// one picture per track waits (a newer one replaces it), so a slow reader only loses pictures.
class ViewOut {
public:
    explicit ViewOut(int fd);
    ~ViewOut();
    void put(int t, Image &&img);
    std::atomic<uint64_t> written{0}, lost{0};

private:
    void loop();
    int fd_;
    std::mutex m_;
    std::condition_variable cv_;
    Image slot_[3];
    bool full_[3] = {false, false, false}, stop_ = false;
    std::thread th_;
};

class FrameSource;

// One per track for the whole call: the sealer (and its counter) survives reconnect legs and on/off.
class VideoSend {
public:
    using TrackFn = std::function<std::shared_ptr<rtc::Track>()>;
    using MayFn = std::function<bool()>;
    VideoSend(int t, std::unique_ptr<VideoSealer> sealer, TrackFn track, MayFn may);
    ~VideoSend();
    // false: the source is not usable (detail says why; the caller reports video_error source)
    bool on(const std::string &source, std::string &detail);
    void off();
    void request_key() { force_key_ = true; }
    json stats() const;

private:
    void loop(std::unique_ptr<FrameSource> src);
    void fail(const char *why);
    int t_, fps_, kbps_;
    std::unique_ptr<VideoSealer> sealer_;
    TrackFn track_;
    MayFn may_;
    std::thread th_;
    std::atomic<bool> running_{false}, force_key_{true}, said_on_{false};
    std::atomic<uint64_t> sent_{0}, keyframes_{0}, size_min_{UINT64_MAX}, size_max_{0}, seal_fail_{0}, ctr_{0};
};

// One per track for the whole call. on_rtp() runs on libdatachannel's thread and never decodes: the opened frames
// go to a small queue that the decoder thread empties.
class VideoRecv {
public:
    VideoRecv(int t, VideoOpener *opener, std::mutex *open_m, ViewOut *view);
    ~VideoRecv();
    void set_track(std::shared_ptr<rtc::Track> tr, int pt);   // a new leg: its packets are numbered anew
    void on_rtp(const uint8_t *b, size_t n);
    void tick(double now);                                       // "off" after 3 s without an opened frame
    json stats() const;

private:
    void decode_loop();
    void ask_key(double now);
    int t_;
    VideoOpener *opener_;
    std::mutex *open_m_;
    ViewOut *view_;
    mutable std::mutex m_;                // reassembler, queue, track
    std::condition_variable cv_;
    Vp8Reassembler reasm_;
    std::deque<Bytes> queue_;
    std::weak_ptr<rtc::Track> track_;
    int pt_ = -1;
    bool stop_ = false;
    double last_key_ask_ = 0;
    std::thread th_;
    std::atomic<bool> on_{false}, need_key_{true}, dead_{false};
    std::atomic<double> last_open_{0};
    std::atomic<uint64_t> rx_frames_{0}, opened_{0}, dropped_{0}, decoded_{0}, rx_keys_{0};
    std::atomic<int> rx_w_{0}, rx_h_{0};
    std::atomic<int> yuv_[3] = {{0}, {0}, {0}};
};

// The libdatachannel media handlers of one video track of one leg: our VP8 packetizer, RTCP (receiver reports,
// sender reports), NACK answered from the last packets sent (RtcpNackResponder) and asked for on a gap, PLI/FIR
// from the other side -> a key frame.
std::shared_ptr<rtc::MediaHandler> video_handlers(uint32_t ssrc, int pt, std::function<void()> on_key_request);

}  // namespace osyr
