// osyr-call-rtc: 1:1 video (docs/VIDEO-CALLS-PLAN.md 5, 8.2): camera and screen tracks of a private call.
//
//   send   a source (raw I420 frames from an inherited fd, or a test pattern in test builds) at a FIXED frame rate
//          (no new frame: the last one again) -> libvpx VP8 realtime, CBR, error resilient, no frame dropping, a key
//          frame every 10 s and on PLI/FIR -> sealed whole (videocrypt) -> VP8 RTP packets (vp8rtp)
//   recv   RTP -> reassembled sealed frame (bounded, vp8rtp) -> opened (authenticated) -> the still-encoded VP8
//          frame to --view-fd if given (non-blocking: a slow reader loses frames up to the next key frame, never
//          the network). This process holds the keys, so it never decodes the other side's video: osyr-call-view
//          does, inside its own sandbox (plan 8.2). It reads only the key-frame bit of a frame.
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

// The opened (still encoded) VP8 frames, to the viewer's fd: u8 track, u32le length, the frame; length 0 = that
// track stopped. One writer thread; each track's frames wait in a short queue (VIEW_QUEUE frames, VIEW_QUEUE_BYTES):
// when a slow reader lets it fill, the track's queue is emptied and the track starts again at its next key frame (a
// VP8 frame cannot be decoded without the ones before it), so a slow reader only loses frames.
constexpr size_t VIEW_QUEUE = 16, VIEW_QUEUE_BYTES = 8u << 20;
class ViewOut {
public:
    explicit ViewOut(int fd);
    ~ViewOut();
    // false when the frame was not queued (the queue was full, or the track waits for a key frame): the caller asks
    // the other side for a key frame
    bool put(int t, Bytes &&frame, bool key);
    void stop(int t);   // a length-0 record: the viewer removes that track's tile
    std::atomic<uint64_t> written[3] = {{0}, {0}, {0}}, lost[3] = {{0}, {0}, {0}};

private:
    void loop();
    int fd_;
    std::mutex m_;
    std::condition_variable cv_;
    std::deque<Bytes> q_[3];      // an empty Bytes = the stop record
    size_t bytes_[3] = {0, 0, 0};
    bool need_key_[3] = {true, true, true}, stop_ = false;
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
#ifdef OSYR_RTC_TEST_HOOKS
    // test builds only: the next n frames sent are random bytes (sealed as usual), as a hostile sender's would be
    void test_garbage(int n) { garbage_ = n; }
#endif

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
    std::atomic<int> garbage_{0};
};

// One per track for the whole call. on_rtp() runs on libdatachannel's thread: it opens the frame and hands it, still
// encoded, to the view (never decoded here).
class VideoRecv {
public:
    VideoRecv(int t, VideoOpener *opener, std::mutex *open_m, ViewOut *view);
    void set_track(std::shared_ptr<rtc::Track> tr, int pt);   // a new leg: its packets are numbered anew
    void on_rtp(const uint8_t *b, size_t n);
    void tick(double now);                                       // "off" after 3 s without an opened frame
    void request_key() { ask_key(now_ms(), true); }              // {"op":"keyframe"}: the viewer (re)started
    json stats() const;

private:
    void ask_key(double now, bool now_anyway = false);
    int t_;
    VideoOpener *opener_;
    std::mutex *open_m_;
    ViewOut *view_;
    mutable std::mutex m_;                // reassembler, track
    Vp8Reassembler reasm_;
    std::weak_ptr<rtc::Track> track_;
    int pt_ = -1;
    double last_key_ask_ = 0;
    std::atomic<bool> on_{false}, need_key_{true};
    std::atomic<double> last_open_{0};
    std::atomic<uint64_t> rx_frames_{0}, opened_{0}, dropped_{0}, rx_keys_{0}, key_asks_{0};
};

// The libdatachannel media handlers of one video track of one leg: our VP8 packetizer, RTCP (receiver reports,
// sender reports), NACK answered from the last packets sent (RtcpNackResponder) and asked for on a gap, PLI/FIR
// from the other side -> a key frame.
std::shared_ptr<rtc::MediaHandler> video_handlers(uint32_t ssrc, int pt, std::function<void()> on_key_request);

}  // namespace osyr
