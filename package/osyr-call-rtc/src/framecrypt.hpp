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

// ---------- group calls (docs/GROUP-CALLS-PLAN.md 5.3; groupcrypto.js / groupcrypto.py are the definition) ----------
//
//   frame  = header(KID, ctr) || AES-256-GCM(key_step, salt XOR u96(ctr), aad = header, padded) || tag(16)
//   padded = u16(len opus) || opus || zeros, to a multiple of GROUP_PAD (64): with Opus 24 kbit/s CBR every frame
//            is ONE unit, 80 bytes sealed; a frame that would need more is never sent (counted as oversize)
//   KID    = slot * 2^32 + epoch * 2^16 + step, step = ctr / 2^20, ctr < 2^36 (per sender and epoch)
//   key_0  = base = HKDF(K, "osyr-group frame key v1" || u16 slot || u16 epoch), salt likewise ("... salt v1", 12):
//            both made by Python (groupcrypto.frame_keys) and handed over; the helper never sees K.
//            key_(s+1) = HKDF(key_s, "osyr-group ratchet v1", 32), empty salt.
//   opener: the key comes from the KID only (slot and epoch), never from the connection; replay window 128 per
//           slot and epoch; at most one step ahead, moved only by an authentic frame; non-canonical padding refused.
constexpr size_t GROUP_PAD = 64;
constexpr uint64_t GROUP_STEP = 1ULL << 20;
constexpr uint64_t GROUP_CTR_MAX = 1ULL << 36;
constexpr size_t GROUP_MAX_STREAMS = 256;          // (slot, epoch) keys held at once

Bytes hkdf32(const Bytes &key, const char *info);   // HKDF-SHA256, empty salt, 32 bytes
uint64_t group_kid(uint32_t slot, uint32_t epoch, uint32_t step);
bool pad_unit(const uint8_t *frame, size_t n, size_t unit, Bytes &out);
bool unpad_unit(const Bytes &p, size_t unit, Bytes &out);

// ONE per member, for every connection (one counter): the helper encodes once and sends the same sealed frame to all.
class GroupSealer {
public:
    explicit GroupSealer(uint32_t slot) : slot_(slot) {}
    ~GroupSealer();
    GroupSealer(const GroupSealer &) = delete;
    GroupSealer &operator=(const GroupSealer &) = delete;
    // A new epoch's key (base, salt); the counter starts again at start_counter (tests only: not 0).
    bool set_key(uint32_t epoch, const Bytes &base, const Bytes &salt, uint64_t start_counter = 0);
    bool has_key() const { return gcm_ != nullptr; }
    uint32_t epoch() const { return epoch_; }
    bool seal(const uint8_t *frame, size_t n, Bytes &out);  // false: nothing to send
    uint64_t counter() const { return ctr_; }

private:
    uint32_t slot_, epoch_ = 0;
    uint64_t ctr_ = 0, step_ = 0;
    Bytes salt_, raw_;
    Gcm *gcm_ = nullptr;
};

struct GroupDrops {
    uint64_t bad = 0, replay = 0, old = 0, nokey = 0;
    uint64_t total() const { return bad + replay + old + nokey; }
};

class GroupOpener {
public:
    GroupOpener() = default;
    ~GroupOpener();
    GroupOpener(const GroupOpener &) = delete;
    GroupOpener &operator=(const GroupOpener &) = delete;
    bool add_key(uint32_t slot, uint32_t epoch, const Bytes &base, const Bytes &salt);
    void retire(uint32_t below_epoch, double at_ms);  // older epochs' keys die at at_ms (frames in flight)
    void forget(uint32_t slot);                       // a member left or was removed: its keys go at once
    void forget_all();
    // true: out = the opus frame, slot = its sender (from the KID)
    bool open(const uint8_t *buf, size_t n, double now_ms, Bytes &out, uint32_t &slot);
    GroupDrops dropped;
    size_t streams() const { return streams_.size(); }

private:
    struct Step { Bytes raw; Gcm *gcm; };
    struct Stream {
        Bytes salt;
        std::map<uint64_t, Step> keys;
        uint64_t top = 0;
        int64_t highest = -1;
        std::set<uint64_t> seen;
        double expires = -1;
    };
    void drop_stream(std::map<uint64_t, Stream>::iterator it);
    std::map<uint64_t, Stream> streams_;  // key: slot << 16 | epoch
};

}  // namespace osyr
