// OSYR private calls: the VP8 RTP payload (RFC 7741) of the helper's video, written here because libdatachannel
// 0.23.2 has no VP8 packetizer or depacketizer (docs/VIDEO-CALLS-PLAN.md 8.2).
//
// What travels is a SEALED frame (videocrypt.hpp: synthetic prefix || header || ciphertext): the sender seals the
// whole encoded frame first, then cuts the sealed bytes into packets; the receiver puts them back together and only
// then opens the frame (only an opened, authenticated frame goes on, to the viewer's decoder). The synthetic prefix is the
// start of the first packet's payload, where a browser's depacketizer looks for the key-frame bit.
//
// Payload descriptor, always 4 bytes: X=1, N=0, S on the first packet of a frame, PID 0; I=1; a 15-bit PictureID
// (M=1) that counts frames. The receiver reads any valid RFC 7741 descriptor (L, T, K, 7-bit PictureID).
//
// Hostile input (Vp8Reassembler): every length checked; a frame at most VP8_MAX_FRAME_BYTES and
// VP8_MAX_PACKETS packets; at most VP8_MAX_PENDING incomplete frames and VP8_MAX_PENDING_BYTES in all; an
// incomplete frame is dropped after VP8_FRAME_TIMEOUT_MS, or VP8_HOLD_MS after a newer frame is complete (frames
// leave in order); sequence numbers are unwrapped (16-bit wrap); duplicates, late packets and frames whose packets
// do not fit their first/last are dropped. Unit-tested by tests/vp8_test.cpp.
#pragma once

#include <cstddef>
#include <cstdint>
#include <map>
#include <vector>

namespace osyr {

using Bytes = std::vector<uint8_t>;

constexpr size_t VP8_MAX_PAYLOAD = 1100;                  // descriptor + data, per RTP packet
constexpr size_t VP8_DESCRIPTOR = 4;
constexpr size_t VP8_MAX_FRAME_BYTES = (4u << 20) + 64;   // a sealed frame (videocrypt: 4 MiB bucket + overhead)
constexpr size_t VP8_MAX_PACKETS = 4096;
constexpr size_t VP8_MAX_PENDING = 16;
constexpr size_t VP8_MAX_PENDING_BYTES = 8u << 20;
constexpr double VP8_FRAME_TIMEOUT_MS = 1000;
constexpr double VP8_HOLD_MS = 200;               // an incomplete frame ahead of a complete one

// The RTP payloads of one frame (each = descriptor || part of the frame); empty if the frame is empty or too big.
std::vector<Bytes> vp8_packetize(const uint8_t *frame, size_t n, uint16_t picture_id, size_t max_payload = VP8_MAX_PAYLOAD);

// Parses an RFC 7741 payload descriptor: false if malformed or nothing follows it.
bool vp8_descriptor(const uint8_t *p, size_t n, bool &start, unsigned &pid, size_t &len);

struct Vp8Stats {
    uint64_t packets = 0, bad_packets = 0, late = 0, duplicate = 0, frames = 0, incomplete = 0, oversize = 0;
};

class Vp8Reassembler {
public:
    // One RTP packet's payload; complete frames are appended to out, in order. now_ms: a monotonic clock.
    void push(uint16_t seq, uint32_t ts, bool marker, const uint8_t *payload, size_t n, double now_ms,
              std::vector<Bytes> &out);
    void expire(double now_ms);   // drops incomplete frames older than the timeout
    void reset();                  // a new connection numbers its packets anew
    // true once after a frame was lost (dropped, skipped or timed out): ask the sender for a key frame
    bool take_loss() { bool l = loss_; loss_ = false; return l; }
    Vp8Stats stats;
    size_t pending() const { return frames_.size(); }
    size_t pending_bytes() const { return bytes_; }

private:
    struct Frame {
        double first_ms = 0;
        size_t bytes = 0;
        bool complete = false;
        int64_t start = -1, end = -1;     // unwrapped sequence numbers of the first and last packet, once seen
        std::map<int64_t, Bytes> pkts;    // unwrapped seq -> data after the descriptor
    };
    void drop(std::map<uint32_t, Frame>::iterator it, bool lost);
    void deliver(double now_ms, std::vector<Bytes> &out);
    int64_t unwrap(uint16_t seq);
    std::map<uint32_t, Frame> frames_;   // by RTP timestamp
    size_t bytes_ = 0;
    bool started_ = false, loss_ = false;
    int64_t highest_ = 0, done_ = -1;     // highest seq seen; last seq of the last delivered frame
};

}  // namespace osyr
