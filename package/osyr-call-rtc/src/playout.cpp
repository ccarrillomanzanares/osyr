// The playout buffer (see playout.hpp).
#include "playout.hpp"

#include <opus.h>

#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace osyr {

static constexpr int MIN_TARGET = 2, MAX_TARGET = 10;  // frames of 20 ms
static constexpr int MAX_LOST_RUN = 5;                 // concealed frames before going silent
static constexpr int TRIM_EXTRA = 8;                   // frames over the target before trimming
static constexpr int64_t RESET_GAP = 500;              // a jump this far (10 s) is a new stream
static constexpr size_t MAX_QUEUE = 256;               // frames held (a flood from the other side: oldest go)
static constexpr size_t MAX_FIFO = 12 * 960;           // decoded samples ahead (240 ms; long frames cannot pile up)

Playout::Playout() {
    int err = 0;
    dec_ = opus_decoder_create(RATE, 1, &err);
    if (err != OPUS_OK || !dec_) throw std::runtime_error("opus decoder");
}

Playout::~Playout() { opus_decoder_destroy(dec_); }

void Playout::reset() {
    std::lock_guard<std::mutex> l(m_);
    q_.clear();
    started_ = playing_ = have_transit_ = false;
    lost_run_ = 0;
}

void Playout::push(uint16_t seq, uint32_t rtp_ts, std::vector<uint8_t> opus, double now_ms) {
    std::lock_guard<std::mutex> l(m_);
    int64_t ext;
    if (!started_) { ext = seq; started_ = true; highest_ = ext; }
    else ext = highest_ + (int16_t)(uint16_t)(seq - (uint16_t)highest_);
    if (ext > highest_ + RESET_GAP || ext < highest_ - RESET_GAP) {  // the other side started again
        q_.clear(); playing_ = false; highest_ = ext; have_transit_ = false;
    }
    if (playing_ && ext < next_) { st_.late++; return; }
    if (q_.count(ext)) { st_.dup++; return; }
    if (ext > highest_) highest_ = ext;
    q_.emplace(ext, std::move(opus));
    while (q_.size() > MAX_QUEUE) { q_.erase(q_.begin()); st_.trimmed++; }

    // RFC 3550 interarrival jitter, in milliseconds.
    double transit = now_ms - (double)rtp_ts / (RATE / 1000.0);
    if (have_transit_) {
        double d = std::fabs(transit - transit_);
        if (d < 10000) jitter_ += (d - jitter_) / 16.0;
    }
    transit_ = transit; have_transit_ = true;
    target_ = std::clamp((int)std::ceil((20.0 + 3.0 * jitter_) / 20.0), MIN_TARGET, MAX_TARGET);
}

void Playout::decode(const uint8_t *data, size_t n, bool fec) {
    int16_t pcm[5760];  // 120 ms, Opus's longest frame
    int frame = BLOCK;
    if (data && !fec) {
        int s = opus_packet_get_nb_samples(data, (opus_int32)n, RATE);
        if (s > 0 && s <= 5760) frame = s;
    }
    int got = opus_decode(dec_, data, (opus_int32)n, pcm, frame, fec ? 1 : 0);
    if (got < 0) {  // a frame that opened but does not decode: conceal it
        got = opus_decode(dec_, nullptr, 0, pcm, BLOCK, 0);
        if (got < 0) { got = BLOCK; std::fill(pcm, pcm + BLOCK, 0); }
    }
    fifo_.insert(fifo_.end(), pcm, pcm + got);
    if (fifo_.size() > MAX_FIFO) fifo_.erase(fifo_.begin(), fifo_.begin() + (long)(fifo_.size() - MAX_FIFO));
}

void Playout::decode_next() {
    if (!playing_) {
        if ((int)q_.size() >= target_) { playing_ = true; next_ = q_.begin()->first; lost_run_ = 0; }
        else { fifo_.insert(fifo_.end(), BLOCK, 0); st_.silence++; return; }
    }
    // Too deep (the other side's clock runs faster, or a burst arrived): drop the oldest down to the target.
    if ((int)q_.size() > target_ + TRIM_EXTRA) {
        while ((int)q_.size() > target_) { q_.erase(q_.begin()); st_.trimmed++; }
        next_ = q_.begin()->first;
    }
    if (q_.empty()) {
        st_.underruns++;
        if (++lost_run_ > MAX_LOST_RUN) { playing_ = false; fifo_.insert(fifo_.end(), BLOCK, 0); st_.silence++; return; }
        // Conceal, but keep waiting for next_: when it is only late it still plays (the delay grows by one
        // block, and trimming takes it back if it piles up); when it is lost, the gap is handled below.
        decode(nullptr, 0, false); st_.plc++;
        return;
    }
    auto it = q_.begin();
    if (it->first < next_) { q_.erase(it); st_.late++; decode_next(); return; }
    if (it->first == next_) {
        decode(it->second.data(), it->second.size(), false);
        q_.erase(it); st_.played++; lost_run_ = 0; next_++;
        return;
    }
    // next_ is missing but a later frame is here: its in-band FEC carries a copy of this one.
    if (it->first == next_ + 1) { decode(it->second.data(), it->second.size(), true); st_.fec++; }
    else { decode(nullptr, 0, false); st_.plc++; }
    next_++;
}

void Playout::pull(int16_t *pcm) {
    std::lock_guard<std::mutex> l(m_);
    int guard = 0;
    while ((int)fifo_.size() < BLOCK && guard++ < 8) decode_next();
    if ((int)fifo_.size() < BLOCK) fifo_.insert(fifo_.end(), BLOCK - fifo_.size(), 0);
    std::copy(fifo_.begin(), fifo_.begin() + BLOCK, pcm);
    fifo_.erase(fifo_.begin(), fifo_.begin() + BLOCK);
}

PlayoutStats Playout::stats() {
    std::lock_guard<std::mutex> l(m_);
    PlayoutStats s = st_;
    s.target = target_;
    s.depth = (int)q_.size();
    s.fifo = (int)fifo_.size();
    s.jitter_ms = jitter_;
    return s;
}

}  // namespace osyr
