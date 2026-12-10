// Frame sealing against tests/call_vectors.json (the same bytes as callcrypto.js and callcrypto.py).
// Usage: framecrypt-test tests/call_vectors.json      exit 0 = all passed
#include "framecrypt.hpp"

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

int main(int argc, char **argv) {
    if (argc != 2) { std::fprintf(stderr, "usage: framecrypt-test call_vectors.json\n"); return 2; }
    std::ifstream f(argv[1]);
    json v = json::parse(f)["frames"];
    Bytes key = hx(v["key"]), salt = hx(v["salt"]);

    // headers, both ways
    for (auto &h : v["headers"]) {
        uint64_t kid = h["kid"], ctr = h["ctr"];
        Bytes want = hx(h["header"]);
        ok(frame_header(kid, ctr) == want, "header " + std::to_string(ctr));
        uint64_t k2, c2; size_t len;
        ok(parse_frame_header(want.data(), want.size(), k2, c2, len) && k2 == kid && c2 == ctr && len == want.size(), "parse header " + std::to_string(ctr));
    }
    { uint64_t k, c; size_t l; Bytes bad = {0x0f}; ok(!parse_frame_header(bad.data(), 1, k, c, l), "truncated header refused"); }

    // padding (plan 7.3): every frame a multiple of 128 inside the AEAD, only the canonical form opens
    ok(v["pad"].get<size_t>() == FRAME_PAD, "FRAME_PAD = 128");
    for (auto &pd : v["pads"]) {
        size_t len = pd["len"], want = pd["padded"];
        Bytes f(len, 0x5a), p, back;
        ok(pad_frame(f.data(), len, p) && p.size() == want && unpad_frame(p, back) && back == f, "pad " + std::to_string(len) + " -> " + std::to_string(want));
    }
    {
        Bytes f(80, 1), p, back;
        pad_frame(f.data(), f.size(), p);
        Bytes q = p; q[127] = 1; ok(!unpad_frame(q, back), "non-zero padding refused");
        q = p; q[0] = 1; ok(!unpad_frame(q, back), "length past the end refused");
        q = p; q.resize(256, 0); ok(!unpad_frame(q, back), "more padding than needed refused");
        q = p; q.resize(100); ok(!unpad_frame(q, back), "not a multiple of 128 refused");
        Bytes big(65536, 0); ok(!pad_frame(big.data(), big.size(), q), "frame over 65535 refused");
    }

    // ratchet
    Bytes k = key;
    for (size_t e = 0; e < v["ratchet"].size(); e++) {
        ok(tohex(k) == v["ratchet"][e].get<std::string>(), "ratchet epoch " + std::to_string(e));
        k = ratchet_key(k);
    }

    // seal: each vector from its own counter (the key ratcheted up to its epoch)
    for (auto &fr : v["frames"]) {
        uint64_t ctr = fr["ctr"];
        FrameSealer s(key, salt, ctr);
        Bytes pt = hx(fr["pt"]), out;
        ok(s.seal(pt.data(), pt.size(), out) && tohex(out) == fr["frame"].get<std::string>(), "seal ctr " + std::to_string(ctr));
    }

    // open in order: epochs 0 and 1 open (one epoch ahead), epoch 3 is too far ahead
    FrameOpener o(key, salt);
    for (auto &fr : v["frames"]) {
        uint64_t ctr = fr["ctr"];
        Bytes buf = hx(fr["frame"]), out;
        bool r = o.open(buf.data(), buf.size(), out);
        if (ctr < 2 * FRAME_RATCHET) ok(r && tohex(out) == fr["pt"].get<std::string>() && buf.size() % FRAME_PAD == (frame_header(ctr / FRAME_RATCHET, ctr).size() + 16) % FRAME_PAD, "open ctr " + std::to_string(ctr));
        else ok(!r, "too far ahead refused, ctr " + std::to_string(ctr));
    }
    ok(o.dropped.epoch >= 1, "epoch drops counted");
    {
        Bytes buf = hx(v["frames"][0]["frame"]), out;  // ctr 0, long behind the highest now
        ok(!o.open(buf.data(), buf.size(), out) && o.dropped.old == 1, "old frame dropped");
    }

    // replay, tamper, wrong key, sequential seal/open across an epoch
    {
        FrameSealer s(key, salt, FRAME_RATCHET - 2);
        FrameOpener op(key, salt);
        Bytes pt = {1, 2, 3, 4, 5}, a, out;
        // the opener starts at epoch 0, these frames are in epochs 0 and 1
        int good = 0;
        for (int i = 0; i < 4; i++) { s.seal(pt.data(), pt.size(), a); if (op.open(a.data(), a.size(), out) && out == pt) good++; }
        ok(good == 4, "seal/open across the epoch change");
        ok(!op.open(a.data(), a.size(), out) && op.dropped.replay == 1, "replay dropped");
        s.seal(pt.data(), pt.size(), a);
        a[a.size() - 1] ^= 1;
        ok(!op.open(a.data(), a.size(), out) && op.dropped.bad == 1, "tampered tag dropped");
        s.seal(pt.data(), pt.size(), a);
        a[0] ^= 0x01;  // header is authenticated (aad)
        ok(!op.open(a.data(), a.size(), out), "tampered header dropped");
        Bytes other(32, 7);
        FrameOpener wrong(other, salt);
        FrameSealer s2(key, salt);
        s2.seal(pt.data(), pt.size(), a);
        ok(!wrong.open(a.data(), a.size(), out) && wrong.dropped.bad == 1, "wrong key: dropped, nothing returned");
        // a forged frame of the next epoch does not move the ratchet
        FrameOpener op2(key, salt);
        Bytes forged = frame_header(1, FRAME_RATCHET);
        forged.resize(forged.size() + 20, 0xaa);
        ok(!op2.open(forged.data(), forged.size(), out), "forged next-epoch frame dropped");
        FrameSealer s3(key, salt);
        s3.seal(pt.data(), pt.size(), a);
        ok(op2.open(a.data(), a.size(), out), "epoch 0 still opens after a forged epoch-1 frame");
    }
    {
        FrameSealer s(key, salt, FRAME_CTR_MAX - 1, true);  // the key stands for that epoch's key
        Bytes pt = {9}, a;
        ok(s.seal(pt.data(), 1, a), "last counter seals");
        ok(!s.seal(pt.data(), 1, a) && a.empty(), "counter exhausted: refused");
    }
    std::printf("framecrypt: %d passed, %d failed\n", passes, fails);
    return fails ? 1 : 0;
}
