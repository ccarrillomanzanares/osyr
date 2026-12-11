// VP8 RTP payload (RFC 7741) for sealed frames: see vp8rtp.hpp.
#include "vp8rtp.hpp"

#include <cstring>

namespace osyr {

std::vector<Bytes> vp8_packetize(const uint8_t *frame, size_t n, uint16_t picture_id, size_t max_payload) {
    std::vector<Bytes> out;
    if (!frame || n == 0 || n > VP8_MAX_FRAME_BYTES || max_payload <= VP8_DESCRIPTOR) return out;
    size_t room = max_payload - VP8_DESCRIPTOR;
    size_t count = (n + room - 1) / room;
    if (count > VP8_MAX_PACKETS) return out;
    size_t base = n / count, extra = n % count, o = 0;   // even sizes: the last packet is no smaller than the rest
    picture_id &= 0x7fff;
    for (size_t i = 0; i < count; i++) {
        size_t len = base + (i >= count - extra ? 1 : 0);
        Bytes p(VP8_DESCRIPTOR + len);
        p[0] = (uint8_t)(0x80 | (i == 0 ? 0x10 : 0));   // X, S on the first, PID 0
        p[1] = 0x80;                                     // I: a PictureID follows
        p[2] = (uint8_t)(0x80 | (picture_id >> 8));      // M: 15 bits
        p[3] = (uint8_t)(picture_id & 0xff);
        std::memcpy(p.data() + VP8_DESCRIPTOR, frame + o, len);
        o += len;
        out.push_back(std::move(p));
    }
    return out;
}

bool vp8_descriptor(const uint8_t *p, size_t n, bool &start, unsigned &pid, size_t &len) {
    if (!p || n < 1) return false;
    size_t o = 1;
    start = (p[0] & 0x10) != 0;
    pid = p[0] & 0x07;
    if (p[0] & 0x80) {  // X: extension byte
        if (n < 2) return false;
        uint8_t x = p[1];
        o = 2;
        if (x & 0x80) {  // I: PictureID, 7 or 15 bits
            if (n < o + 1) return false;
            o += (p[o] & 0x80) ? 2 : 1;
        }
        if (x & 0x40) o += 1;            // L: TL0PICIDX
        if (x & 0x30) o += 1;            // T or K: TID/Y/KEYIDX
    }
    if (o >= n) return false;            // a descriptor with nothing after it
    len = o;
    return true;
}

int64_t Vp8Reassembler::unwrap(uint16_t seq) {
    if (!started_) {
        started_ = true;
        highest_ = (int64_t)seq + (1LL << 32);
        return highest_;
    }
    int64_t ext = highest_ + (int16_t)(uint16_t)(seq - (uint16_t)highest_);
    if (ext > highest_) highest_ = ext;
    return ext;
}

void Vp8Reassembler::drop(std::map<uint32_t, Frame>::iterator it, bool lost) {
    bytes_ -= it->second.bytes;
    if (lost) { stats.incomplete++; loss_ = true; }
    frames_.erase(it);
}

void Vp8Reassembler::reset() {
    frames_.clear();
    bytes_ = 0;
    started_ = false;
    highest_ = 0;
    done_ = -1;
}

void Vp8Reassembler::expire(double now_ms) {
    for (auto it = frames_.begin(); it != frames_.end();) {
        auto next = std::next(it);
        if (now_ms - it->second.first_ms > VP8_FRAME_TIMEOUT_MS) drop(it, true);
        it = next;
    }
}

void Vp8Reassembler::push(uint16_t seq, uint32_t ts, bool marker, const uint8_t *payload, size_t n, double now_ms,
                          std::vector<Bytes> &out) {
    stats.packets++;
    bool start;
    unsigned pid;
    size_t dl;
    if (!vp8_descriptor(payload, n, start, pid, dl)) { stats.bad_packets++; return; }
    start = start && pid == 0;
    expire(now_ms);
    int64_t s = unwrap(seq);
    if (done_ >= 0 && s <= done_) { stats.late++; return; }
    size_t size = n - dl;

    auto it = frames_.find(ts);
    if (it == frames_.end()) {
        while (frames_.size() >= VP8_MAX_PENDING) {   // too many incomplete frames: the oldest goes
            auto oldest = frames_.begin();
            for (auto x = frames_.begin(); x != frames_.end(); ++x)
                if (x->second.first_ms < oldest->second.first_ms) oldest = x;
            drop(oldest, true);
        }
        it = frames_.emplace(ts, Frame{}).first;
        it->second.first_ms = now_ms;
    }
    Frame &f = it->second;
    if (f.pkts.count(s)) { stats.duplicate++; return; }
    if (f.bytes + size > VP8_MAX_FRAME_BYTES || f.pkts.size() + 1 > VP8_MAX_PACKETS) {
        stats.oversize++;
        drop(it, true);
        return;
    }
    while (bytes_ + size > VP8_MAX_PENDING_BYTES) {   // too much held: older frames go first, then this one
        auto oldest = frames_.end();
        for (auto x = frames_.begin(); x != frames_.end(); ++x)
            if (x != it && (oldest == frames_.end() || x->second.first_ms < oldest->second.first_ms)) oldest = x;
        if (oldest == frames_.end()) { stats.oversize++; drop(it, true); return; }
        drop(oldest, true);
    }
    if ((start && f.start >= 0 && f.start != s) || (marker && f.end >= 0 && f.end != s)) {   // two firsts or lasts
        stats.bad_packets++;
        drop(it, true);
        return;
    }
    f.pkts.emplace(s, Bytes(payload + dl, payload + n));
    f.bytes += size;
    bytes_ += size;
    if (start) f.start = s;
    if (marker) f.end = s;
    if (f.start >= 0 && f.end >= 0) {
        int64_t count = f.end - f.start + 1;
        if (count < 1 || count > (int64_t)VP8_MAX_PACKETS || f.pkts.begin()->first < f.start ||
            f.pkts.rbegin()->first > f.end) {
            stats.bad_packets++;
            drop(it, true);
        } else if ((int64_t)f.pkts.size() == count) f.complete = true;   // (keys unique, inside [start, end])
    }
    deliver(now_ms, out);
}

// Complete frames leave in sequence order. An incomplete frame ahead of a complete one, or a gap before it, is
// waited for (a NACK may bring the packets back) for VP8_HOLD_MS, then given up as lost. (Pushes run deliver():
// frames come at a fixed rate, so a held frame leaves with the next packet after the hold.)
void Vp8Reassembler::deliver(double now_ms, std::vector<Bytes> &out) {
    while (!frames_.empty()) {
        auto head = frames_.begin();
        bool later_complete = false;
        for (auto x = frames_.begin(); x != frames_.end(); ++x) {
            if (x->second.pkts.begin()->first < head->second.pkts.begin()->first) head = x;
            later_complete |= x->second.complete;
        }
        Frame &f = head->second;
        if (!f.complete) {
            if (later_complete && now_ms - f.first_ms > VP8_HOLD_MS) { drop(head, true); continue; }
            return;
        }
        // packets missing before it (a whole frame not seen yet): wait a little for them too
        if (done_ >= 0 && f.start != done_ + 1 && now_ms - f.first_ms <= VP8_HOLD_MS) return;
        Bytes frame;
        frame.reserve(f.bytes);
        for (auto &kv : f.pkts) frame.insert(frame.end(), kv.second.begin(), kv.second.end());
        if (done_ >= 0 && f.start != done_ + 1) loss_ = true;   // a frame in between never came
        done_ = f.end;
        drop(head, false);
        stats.frames++;
        out.push_back(std::move(frame));
    }
}

}  // namespace osyr
