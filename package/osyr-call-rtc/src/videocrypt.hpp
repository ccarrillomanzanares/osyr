// OSYR private calls: 1:1 video frame sealing (docs/VIDEO-CALLS-PLAN.md 5.1-5.4) for the helper osyr-call-rtc.
//
// The same bytes as VideoSealer / VideoOpener in usr/share/osyr/call/videocrypto.js (whose header comment is the
// byte-exact definition) and osyr/call/videocrypto.py; checked against tests/video_vectors.json (videocrypt-test):
//
//   tracks  t = 1 camera, t = 2 screen (t = 0 is the voice: framecrypt.hpp, unchanged)
//   keys    base_t = HKDF(k_dir, "osyr-call track key v1" || u8(t), 32), salt_t = HKDF(k_dir, "osyr-call track
//           salt v1" || u8(t), 12); k_dir = the direction's voice key; ratchet as voice ("osyr-call ratchet v1")
//   KID     t * 2^32 + step, step = ctr / 2^20; 0 <= ctr < 2^48; one counter per track (separate keys and salts:
//           no nonce is shared with the voice or between tracks)
//   frame   prefix || header || AES-256-GCM(key_step, salt XOR u96(ctr), aad = prefix || header, padded) || tag
//   padded  u32(len) || frame || zeros up to the smallest bucket (256, 288, 336, 368, 416, 464, times 2^k, up to
//           4 MiB); non-canonical padding is refused
//   prefix  the synthetic VP8 start: key frame 10 00 00 9d 01 2a 80 02 68 01, delta 11 00 00; the opener checks
//           that it says the same frame type as the frame inside
#pragma once

#include "framecrypt.hpp"

#include <map>
#include <memory>
#include <set>

namespace osyr {

constexpr int VIDEO_CAMERA = 1, VIDEO_SCREEN = 2;
constexpr uint64_t VIDEO_STEP = 1ULL << 20;
constexpr uint64_t VIDEO_CTR_MAX = 1ULL << 48;
constexpr size_t VIDEO_MAX_FRAME = 4 * (1u << 20) - 4;
constexpr size_t VIDEO_MAX_SEALED = 4 * (1u << 20) + 10 + 13 + 16;  // largest bucket + prefix + header + tag

size_t video_bucket(size_t n);                     // the smallest bucket that holds n bytes; 0 above 4 MiB
bool pad_video(const uint8_t *frame, size_t n, Bytes &out);
bool unpad_video(const Bytes &p, Bytes &out);      // false unless canonical
Bytes vp8_prefix(bool key);
bool split_prefix(const uint8_t *buf, size_t n, bool &key, size_t &len);
inline bool vp8_is_key(const uint8_t *frame, size_t n) { return n > 0 && !(frame[0] & 1); }
// The track's base key and salt (k_dir = the direction's 32-byte voice key)
void video_track_keys(const Bytes &k_dir, int t, Bytes &key, Bytes &salt);
// RFC 9605 header with a KID of at most max_kid_len bytes (5 for 1:1)
bool parse_video_header(const uint8_t *buf, size_t n, size_t max_kid_len, uint64_t &kid, uint64_t &ctr, size_t &len);

// One per sending track; kept for the whole call (across reconnect legs): a counter is never used twice.
class VideoSealer {
public:
    VideoSealer(const Bytes &k_dir, int t, uint64_t start_counter = 0);
    ~VideoSealer();
    VideoSealer(const VideoSealer &) = delete;
    VideoSealer &operator=(const VideoSealer &) = delete;
    bool seal(const uint8_t *frame, size_t n, Bytes &out);  // false: nothing to send
    uint64_t counter() const { return ctr_; }

private:
    int t_;
    Bytes salt_, raw_;
    uint64_t ctr_, step_;
    Gcm *gcm_ = nullptr;
};

struct VideoDrops {
    uint64_t bad = 0, replay = 0, old = 0, nokey = 0;
    uint64_t total() const { return bad + replay + old + nokey; }
};

// One per receiving direction, both tracks. open(): out = the VP8 frame, t = its track (from the KID).
class VideoOpener {
public:
    explicit VideoOpener(const Bytes &k_dir);
    ~VideoOpener();
    VideoOpener(const VideoOpener &) = delete;
    VideoOpener &operator=(const VideoOpener &) = delete;
    bool open(const uint8_t *buf, size_t n, Bytes &out, int &t);
    VideoDrops dropped[3];  // per track (index 1, 2); [0] = frames whose track could not be read

private:
    struct Step { Bytes raw; Gcm *gcm; };
    struct Stream {
        Bytes salt;
        std::map<uint64_t, Step> keys;
        uint64_t top = 0;
        int64_t highest = -1;
        std::set<uint64_t> seen;
    };
    Stream streams_[3];
};

}  // namespace osyr
