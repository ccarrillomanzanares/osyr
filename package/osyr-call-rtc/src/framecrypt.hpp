// OSYR private calls: voice frame sealing (docs/CALLS-PLAN.md 5.4) for the desktop helper osyr-call-rtc.
//
// The same bytes as FrameSealer / FrameOpener in usr/share/osyr/call/callcrypto.js (whose header is the
// byte-exact definition) and osyr/call/callcrypto.py; checked against tests/call_vectors.json:
//
//   frame  = header || AES-256-GCM(key_e, nonce = salt XOR u96(ctr), aad = header, padded) || tag(16)
//   padded = u16(len opus) || opus || zeros, to the next multiple of FRAME_PAD (128): every voice frame is
//            the same size on the wire (no VBR size leak); the opener refuses non-canonical padding
//   header = RFC 9605 section 4.3, shortest form; KID = e = ctr / 2^20; 0 <= ctr < 2^48
//   key_0  = k_ab or k_ba; key_(e+1) = HKDF-SHA256(ikm = key_e, salt = 32 zero bytes,
//            info = "osyr-call ratchet v1", 32). The salt stays.
//   opener: replay window 128; derives at most one epoch ahead; only an authentic frame moves the ratchet.
#pragma once

#include <cstddef>
#include <cstdint>
#include <map>
#include <set>
#include <vector>

namespace osyr {

using Bytes = std::vector<uint8_t>;

constexpr uint64_t FRAME_RATCHET = 1ULL << 20;
constexpr uint64_t FRAME_CTR_MAX = 1ULL << 48;
constexpr uint64_t REPLAY_WINDOW = 128;
constexpr size_t FRAME_PAD = 128;

Bytes frame_header(uint64_t kid, uint64_t ctr);
// Any valid RFC 9605 form; false if malformed or ctr >= FRAME_CTR_MAX.
bool parse_frame_header(const uint8_t *buf, size_t n, uint64_t &kid, uint64_t &ctr, size_t &len);
Bytes ratchet_key(const Bytes &key);
void wipe(Bytes &b);
bool pad_frame(const uint8_t *frame, size_t n, Bytes &out);  // false if n > 65535
bool unpad_frame(const Bytes &p, Bytes &out);                // false unless canonical

class Gcm;  // an OpenSSL AES-256-GCM context for one key

// One per sending direction. Never reuses a counter; refuses FRAME_CTR_MAX and beyond.
class FrameSealer {
public:
    FrameSealer(const Bytes &key, const Bytes &salt, uint64_t start_counter = 0, bool key_is_epoch_key = false);
    ~FrameSealer();
    FrameSealer(const FrameSealer &) = delete;
    FrameSealer &operator=(const FrameSealer &) = delete;
    bool seal(const uint8_t *frame, size_t n, Bytes &out);  // false: nothing to send (drop the frame)
    uint64_t counter() const { return ctr_; }

private:
    Bytes salt_, raw_;
    uint64_t ctr_, epoch_;
    Gcm *gcm_;
};

struct DropCounts {
    uint64_t bad = 0, replay = 0, old = 0, epoch = 0;
    uint64_t total() const { return bad + replay + old + epoch; }
};

// One per receiving direction. open() returns false for a frame to drop (silence, never noise).
class FrameOpener {
public:
    FrameOpener(const Bytes &key, const Bytes &salt);
    ~FrameOpener();
    FrameOpener(const FrameOpener &) = delete;
    FrameOpener &operator=(const FrameOpener &) = delete;
    bool open(const uint8_t *buf, size_t n, Bytes &out);
    DropCounts dropped;

private:
    struct Epoch { Bytes raw; Gcm *gcm; };
    Bytes salt_;
    std::map<uint64_t, Epoch> keys_;
    uint64_t top_ = 0;
    int64_t highest_ = -1;
    std::set<uint64_t> seen_;
};

}  // namespace osyr
