// OSYR private calls: the playout (jitter) buffer of osyr-call-rtc (docs/CALLS-PLAN.md 4.3.1).
//
// The network thread push()es opened Opus frames with their RTP sequence number; the audio thread pull()s
// exactly one 20 ms block (960 samples, 48 kHz mono) every 20 ms. Frames are played in sequence order after a
// target delay that follows the measured jitter (RFC 3550 estimate, 2 to 10 frames). A missing frame is rebuilt
// from the next one's in-band FEC when that one is already here, or by Opus packet loss concealment; after
// a few losses in a row it plays silence and buffers again. Late and duplicate frames are dropped; a buffer
// that grows too deep is trimmed back to the target (latency never piles up).
#pragma once

#include <cstdint>
#include <deque>
#include <map>
#include <mutex>
#include <vector>

struct OpusDecoder;

namespace osyr {

struct PlayoutStats {
    uint64_t played = 0, fec = 0, plc = 0, late = 0, dup = 0, trimmed = 0, underruns = 0, silence = 0;
    int target = 0, depth = 0, fifo = 0;  // fifo: decoded samples waiting
    double jitter_ms = 0;
};

class Playout {
public:
    static constexpr int RATE = 48000, BLOCK = 960;  // 20 ms
    Playout();
    ~Playout();
    Playout(const Playout &) = delete;
    Playout &operator=(const Playout &) = delete;

    // now_ms: arrival time (any monotonic clock, milliseconds).
    void push(uint16_t seq, uint32_t rtp_ts, std::vector<uint8_t> opus, double now_ms);
    void pull(int16_t *pcm);  // BLOCK samples
    void reset();             // a new connection (plan 5.8): forget the queue and the sequence, keep the decoder
    PlayoutStats stats();

private:
    void decode_next();  // appends at least one block's worth of samples to fifo_ (lock held)
    void decode(const uint8_t *data, size_t n, bool fec);

    std::mutex m_;
    OpusDecoder *dec_ = nullptr;
    std::map<int64_t, std::vector<uint8_t>> q_;
    std::deque<int16_t> fifo_;
    bool started_ = false, playing_ = false;
    int64_t highest_ = 0, next_ = 0;
    int target_ = 3, lost_run_ = 0;
    bool have_transit_ = false;
    double transit_ = 0, jitter_ = 0;
    PlayoutStats st_;
};

}  // namespace osyr
