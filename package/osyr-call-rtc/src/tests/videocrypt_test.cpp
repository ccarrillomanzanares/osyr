// 1:1 video frames against tests/video_vectors.json (the same bytes as videocrypto.js and videocrypto.py):
// buckets, prefixes, track keys, seal byte-identical, open, tamper, replay, relabelled track, non-canonical
// padding, a prefix that lies about the frame type, truncated input.
// Usage: videocrypt-test tests/video_vectors.json      exit 0 = all passed
#include "gcm.hpp"
#include "videocrypt.hpp"

#include <nlohmann/json.hpp>

#include <cstdio>
#include <fstream>
#include <string>

using json = nlohmann::json;
using namespace osyr;

static int fails = 0, passes = 0;
static void ok(bool c, const std::string &m) {
    if (c) passes++; else { fails++; std::printf("  FAIL %s\n", m.c_str()); }
}
static Bytes hx(const std::string &h) {
    Bytes b(h.size() / 2);
    for (size_t i = 0; i < b.size(); i++) b[i] = (uint8_t)std::stoi(h.substr(2 * i, 2), nullptr, 16);
    return b;
}
static std::string tohex(const Bytes &b) {
    std::string s;
    char t[3];
    for (auto x : b) { std::snprintf(t, 3, "%02x", x); s += t; }
    return s;
}

// seals by hand (step 0): lets a test write what an honest sealer never would
static Bytes seal_raw(const Bytes &k_dir, int t, uint64_t ctr, const Bytes &prefix, const Bytes &padded) {
    Bytes key, salt;
    video_track_keys(k_dir, t, key, salt);
    Bytes aad = prefix, h = frame_header((uint64_t)t << 32, ctr);
    aad.insert(aad.end(), h.begin(), h.end());
    uint8_t iv[12];
    std::memcpy(iv, salt.data(), 12);
    for (int i = 0; i < 8; i++) iv[4 + i] ^= (uint8_t)(ctr >> (8 * (7 - i)));
    Gcm g(key);
    Bytes out = aad;
    g.seal(iv, aad, padded.data(), padded.size(), out);
    return out;
}

int main(int argc, char **argv) {
    if (argc != 2) { std::fprintf(stderr, "usage: videocrypt-test video_vectors.json\n"); return 2; }
    std::ifstream f(argv[1]);
    json v = json::parse(f);

    for (auto &b : v["buckets"]) {
        size_t n = b[0], want = b[1].is_null() ? 0 : b[1].get<size_t>();
        ok(video_bucket(n) == want, "bucket " + std::to_string(n));
    }
    ok(tohex(vp8_prefix(true)) == v["prefix"]["key"].get<std::string>(), "key-frame prefix");
    ok(tohex(vp8_prefix(false)) == v["prefix"]["delta"].get<std::string>(), "delta-frame prefix");
    {
        Bytes p = vp8_prefix(true), x;
        bool key;
        size_t len;
        ok(split_prefix(p.data(), p.size(), key, len) && key && len == 10, "split key prefix");
        x = p; x[7] ^= 1; ok(!split_prefix(x.data(), x.size(), key, len), "a prefix with another size refused");
        ok(!split_prefix(p.data(), 5, key, len), "a short prefix refused");
        Bytes d = {0x11, 0, 1};
        ok(!split_prefix(d.data(), 3, key, len), "a delta prefix with a size refused");
    }
    {
        Bytes fr(1000, 7), p, back;
        ok(pad_video(fr.data(), fr.size(), p) && p.size() == 1024 && unpad_video(p, back) && back == fr, "pad 1000 -> 1024");
        Bytes q = p; q.back() = 1; ok(!unpad_video(q, back), "non-zero padding refused");
        q = p; q.resize(1152, 0); ok(!unpad_video(q, back), "padding to a bigger bucket refused");
        q = p; q[1] = 0x40; ok(!unpad_video(q, back), "length past the end refused");
        Bytes big(VIDEO_MAX_FRAME + 1, 0); ok(!pad_video(big.data(), big.size(), q), "frame above 4 MiB refused");
    }

    json one = v["one"];
    Bytes k_dir = hx(one["k_dir"]);
    for (auto &tk : one["tracks"]) {
        Bytes key, salt;
        video_track_keys(k_dir, tk["t"], key, salt);
        ok(tohex(key) == tk["key"].get<std::string>() && tohex(salt) == tk["salt"].get<std::string>(),
           "track keys t=" + std::to_string(tk["t"].get<int>()));
    }
    for (auto &fr : one["frames"]) {
        int t = fr["t"];
        uint64_t ctr = fr["ctr"];
        VideoSealer s(k_dir, t, ctr);
        Bytes pt = hx(fr["frame"]), out;
        ok(s.seal(pt.data(), pt.size(), out) && tohex(out) == fr["sealed"].get<std::string>(),
           "seal t=" + std::to_string(t) + " ctr " + std::to_string(ctr));
        ok(s.counter() == ctr + 1, "counter moves on");
    }

    // open in order: steps 0 and 1 open; step 32768 is too far ahead (nokey)
    VideoOpener o(k_dir);
    for (auto &fr : one["frames"]) {
        int t = fr["t"], got = 0;
        uint64_t ctr = fr["ctr"];
        Bytes buf = hx(fr["sealed"]), out;
        bool r = o.open(buf.data(), buf.size(), out, got);
        if (ctr / VIDEO_STEP <= 1) ok(r && got == t && tohex(out) == fr["frame"].get<std::string>(), "open ctr " + std::to_string(ctr));
        else ok(!r, "too far ahead refused ctr " + std::to_string(ctr));
        if (ctr / VIDEO_STEP <= 1) ok(!o.open(buf.data(), buf.size(), out, got), "replay refused ctr " + std::to_string(ctr));
    }
    ok(o.dropped[1].replay == 5 && o.dropped[2].replay == 5, "replays counted per track");
    ok(o.dropped[1].nokey == 1 && o.dropped[2].nokey == 1, "far steps counted as nokey");

    // tampering, a relabelled track, lies
    {
        VideoOpener o2(k_dir);
        Bytes good = hx(one["frames"][1]["sealed"]), out;   // t=1, ctr 1, delta frame
        int t;
        for (size_t i = 0; i < good.size(); i += 7) {
            Bytes b = good; b[i] ^= 0x20;
            ok(!o2.open(b.data(), b.size(), out, t), "tampered byte " + std::to_string(i) + " refused");
        }
        Bytes rel = good; rel[4] = 2;   // prefix 3, header byte, then the KID 01 00000000: track 2
        ok(!o2.open(rel.data(), rel.size(), out, t), "relabelled track (camera frame as screen) refused");
        rel = good; rel[4] = 3;
        ok(!o2.open(rel.data(), rel.size(), out, t), "track 3 refused");
        for (size_t n = 0; n < good.size(); n++)
            if (o2.open(good.data(), n, out, t)) { ok(false, "truncated frame opened"); break; }
        ok(o2.open(good.data(), good.size(), out, t) && t == 1, "the untouched frame still opens after all that");

        Bytes key_frame = {0x00, 1, 2, 3, 4}, delta = {0x01, 1, 2, 3, 4}, padded;
        pad_video(key_frame.data(), key_frame.size(), padded);
        Bytes lie = seal_raw(k_dir, 1, 50, vp8_prefix(false), padded);   // a key frame sent with a delta prefix
        ok(!o2.open(lie.data(), lie.size(), out, t) && o2.dropped[1].bad > 0, "a prefix that lies (delta outside, key inside) refused");
        pad_video(delta.data(), delta.size(), padded);
        lie = seal_raw(k_dir, 1, 51, vp8_prefix(true), padded);
        ok(!o2.open(lie.data(), lie.size(), out, t), "a prefix that lies (key outside, delta inside) refused");
        Bytes honest = seal_raw(k_dir, 1, 52, vp8_prefix(false), padded);
        ok(o2.open(honest.data(), honest.size(), out, t) && out == delta, "the same by hand, honest: opens");
        Bytes bad_pad = padded; bad_pad.back() = 9;
        Bytes np = seal_raw(k_dir, 1, 53, vp8_prefix(false), bad_pad);
        ok(!o2.open(np.data(), np.size(), out, t), "non-canonical padding (non-zero) refused");
        Bytes long_pad = padded; long_pad.resize(video_bucket(padded.size() + 1), 0);
        np = seal_raw(k_dir, 1, 54, vp8_prefix(false), long_pad);
        ok(!o2.open(np.data(), np.size(), out, t), "non-canonical padding (a bucket too big) refused");
        ok(!o2.open(nullptr, 0, out, t), "nothing refused");
    }
    // two tracks, same counter: different nonces and keys (never a shared nonce)
    {
        VideoSealer a(k_dir, 1), b(k_dir, 2);
        Bytes fr = {1, 2, 3}, x, y;
        a.seal(fr.data(), fr.size(), x);
        b.seal(fr.data(), fr.size(), y);
        ok(x.size() == y.size() && x != y, "camera and screen differ at the same counter");
    }
    std::printf("videocrypt-test: %d passed, %d failed\n", passes, fails);
    return fails ? 1 : 0;
}
