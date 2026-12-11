// The VP8 RTP payload of sealed frames (vp8rtp.hpp): round trips in and out of order and across the 16-bit
// sequence wrap, and hostile packets (truncated descriptors, duplicates, overlapping frames, huge frames, too many
// frames held, timeouts, random garbage). Run it under ASan/UBSan too (a build with -fsanitize=address,undefined).
// Usage: vp8-test      exit 0 = all passed
#include "vp8rtp.hpp"

#include <algorithm>
#include <cstdio>
#include <random>
#include <string>

using namespace osyr;

static int fails = 0, passes = 0;
static void ok(bool c, const std::string &m) {
    if (c) passes++; else { fails++; std::printf("  FAIL %s\n", m.c_str()); }
}

struct Pkt { uint16_t seq; uint32_t ts; bool marker; Bytes data; };

static std::vector<Pkt> packets(const Bytes &frame, uint16_t seq0, uint32_t ts, uint16_t pid = 1) {
    std::vector<Pkt> out;
    auto ps = vp8_packetize(frame.data(), frame.size(), pid);
    for (size_t i = 0; i < ps.size(); i++) out.push_back({(uint16_t)(seq0 + i), ts, i + 1 == ps.size(), ps[i]});
    return out;
}

static Bytes pattern(size_t n, uint32_t seed) {
    Bytes b(n);
    std::mt19937 r(seed);
    for (auto &x : b) x = (uint8_t)r();
    return b;
}

static std::vector<Bytes> feed(Vp8Reassembler &r, const std::vector<Pkt> &ps, double now = 0) {
    std::vector<Bytes> out;
    for (auto &p : ps) r.push(p.seq, p.ts, p.marker, p.data.data(), p.data.size(), now, out);
    return out;
}

int main() {
    // packetizer
    for (size_t n : {1ul, 100ul, 1095ul, 1096ul, 1097ul, 5000ul, 100000ul, (size_t)(4u << 20)}) {
        Bytes f = pattern(n, (uint32_t)n);
        auto ps = vp8_packetize(f.data(), f.size(), 0x1234);
        bool sizes = !ps.empty(), desc = true;
        size_t total = 0;
        for (size_t i = 0; i < ps.size(); i++) {
            sizes &= ps[i].size() <= VP8_MAX_PAYLOAD && ps[i].size() > VP8_DESCRIPTOR;
            bool s;
            unsigned pid;
            size_t len;
            desc &= vp8_descriptor(ps[i].data(), ps[i].size(), s, pid, len) && len == 4 && s == (i == 0) && pid == 0 &&
                    ps[i][2] == (0x80 | 0x12) && ps[i][3] == 0x34;
            total += ps[i].size() - 4;
        }
        ok(sizes && desc && total == n, "packetize " + std::to_string(n) + " bytes: " + std::to_string(ps.size()) + " packets");
    }
    ok(vp8_packetize(nullptr, 0, 0).empty(), "an empty frame gives no packet");
    { Bytes big(VP8_MAX_FRAME_BYTES + 1); ok(vp8_packetize(big.data(), big.size(), 0).empty(), "a frame too big gives no packet"); }

    // descriptor parsing
    {
        bool s; unsigned pid; size_t len;
        Bytes d;
        d = {0x10, 0xaa}; ok(vp8_descriptor(d.data(), d.size(), s, pid, len) && s && len == 1, "1-byte descriptor");
        d = {0x90, 0x80, 0x05, 0xaa}; ok(vp8_descriptor(d.data(), d.size(), s, pid, len) && len == 3, "7-bit PictureID");
        d = {0x90, 0xf0, 0x81, 0x02, 0x03, 0x04, 0xaa}; ok(vp8_descriptor(d.data(), d.size(), s, pid, len) && len == 6, "I L T K");
        d = {0x80}; ok(!vp8_descriptor(d.data(), d.size(), s, pid, len), "X without its byte refused");
        d = {0x80, 0x80}; ok(!vp8_descriptor(d.data(), d.size(), s, pid, len), "I without PictureID refused");
        d = {0x80, 0x80, 0x80}; ok(!vp8_descriptor(d.data(), d.size(), s, pid, len), "15-bit PictureID cut refused");
        d = {0x90, 0x80, 0x81, 0x02}; ok(!vp8_descriptor(d.data(), d.size(), s, pid, len), "descriptor with no data refused");
        d = {0x80, 0x70, 0x01}; ok(!vp8_descriptor(d.data(), d.size(), s, pid, len), "L and T without their bytes refused");
        ok(!vp8_descriptor(nullptr, 0, s, pid, len), "nothing refused");
    }

    // round trips: in order, reversed, shuffled, across the sequence wrap
    {
        Vp8Reassembler r;
        Bytes f1 = pattern(30000, 1), f2 = pattern(500, 2), f3 = pattern(7000, 3);
        auto p1 = packets(f1, 65520, 1000), p2 = packets(f2, (uint16_t)(65520 + p1.size()), 4000);
        auto p3 = packets(f3, (uint16_t)(65520 + p1.size() + p2.size()), 7000);
        auto out = feed(r, p1);
        ok(out.size() == 1 && out[0] == f1, "in order, across the 16-bit wrap");
        std::reverse(p2.begin(), p2.end());
        out = feed(r, p2);
        ok(out.size() == 1 && out[0] == f2, "one packet frame");
        std::mt19937 g(7);
        std::shuffle(p3.begin(), p3.end(), g);
        out = feed(r, p3);
        ok(out.size() == 1 && out[0] == f3, "shuffled");
        ok(!r.take_loss() && r.pending() == 0 && r.pending_bytes() == 0, "no loss, nothing held");
        out = feed(r, p3);
        ok(out.empty() && r.stats.late == p3.size(), "a whole frame again: late, dropped");
    }
    // frames out of order: the later one waits for the earlier
    {
        Vp8Reassembler r;
        Bytes z = pattern(100, 3), a = pattern(3000, 4), b = pattern(3000, 5);
        auto pz = packets(z, 99 - 0, 0);
        auto pa = packets(a, 100, 1), pb = packets(b, (uint16_t)(100 + pa.size()), 2);
        feed(r, pz, 0);
        auto out = feed(r, pb, 0);
        ok(out.empty(), "a later frame complete first: held (a gap before it)");
        out = feed(r, pa, 10);
        ok(out.size() == 2 && out[0] == a && out[1] == b && !r.take_loss(), "both delivered in order once the first is complete");
    }
    // duplicates
    {
        Vp8Reassembler r;
        Bytes a = pattern(5000, 6);
        auto pa = packets(a, 10, 1);
        std::vector<Pkt> dup;
        for (auto &p : pa) { dup.push_back(p); if (!p.marker) dup.push_back(p); }
        auto out = feed(r, dup);
        ok(out.size() == 1 && out[0] == a && r.stats.duplicate == pa.size() - 1, "duplicates ignored, the frame once");
    }
    // a lost packet: the frame waits, then is dropped as lost once a newer frame is complete for VP8_HOLD_MS
    {
        Vp8Reassembler r;
        Bytes a = pattern(5000, 7), b = pattern(2000, 8), c = pattern(2000, 9);
        auto pa = packets(a, 10, 1), pb = packets(b, (uint16_t)(10 + pa.size()), 2), pc = packets(c, (uint16_t)(10 + pa.size() + pb.size()), 3);
        pa.erase(pa.begin() + 2);
        auto out = feed(r, pa, 0);
        out = feed(r, pb, 50);
        ok(out.empty() && r.pending() == 2, "a frame with a hole holds the next one");
        out = feed(r, pc, 300);
        ok(out.size() == 2 && out[0] == b && out[1] == c && r.take_loss() && r.stats.incomplete == 1,
           "after the hold the hole is dropped as lost; the newer frames come");
        ok(r.pending() == 0 && r.pending_bytes() == 0, "nothing held after");
    }
    // a lost whole frame is a loss too (sequence gap between delivered frames), after the hold
    {
        Vp8Reassembler r;
        auto p1 = packets(pattern(100, 1), 0, 1), p3 = packets(pattern(100, 3), 2, 3), p4 = packets(pattern(100, 4), 3, 4);
        feed(r, p1, 0);
        ok(!r.take_loss(), "first frame, no loss");
        auto out = feed(r, p3, 0);
        ok(out.empty(), "a frame after a gap: held");
        out = feed(r, p4, 300);
        ok(out.size() == 2 && r.take_loss(), "a frame missing in between: given up after the hold, loss reported");
    }
    // timeout
    {
        Vp8Reassembler r;
        auto pa = packets(pattern(5000, 10), 0, 1);
        pa.pop_back();
        feed(r, pa, 0);
        r.expire(500);
        ok(r.pending() == 1, "an incomplete frame is kept for a while");
        r.expire(1500);
        ok(r.pending() == 0 && r.pending_bytes() == 0 && r.take_loss(), "and dropped after the timeout");
    }
    // overlapping / lying frames
    {
        Vp8Reassembler r;
        std::vector<Bytes> out;
        Bytes s = {0x90, 0x80, 0x01, 1, 2, 3}, m = {0x80, 0x80, 0x01, 4, 5};
        r.push(10, 5, false, s.data(), s.size(), 0, out);
        r.push(12, 5, false, s.data(), s.size(), 0, out);   // a second "first" packet of the same frame
        ok(out.empty() && r.pending() == 0 && r.stats.bad_packets == 1, "two first packets in one frame: dropped");
        r.push(20, 6, false, s.data(), s.size(), 0, out);
        r.push(19, 6, false, m.data(), m.size(), 0, out);   // before its first packet
        r.push(21, 6, true, m.data(), m.size(), 0, out);
        ok(out.empty() && r.pending() == 0, "a packet before the frame's first: frame dropped");
        r.push(30, 7, true, m.data(), m.size(), 0, out);
        r.push(28, 7, false, s.data(), s.size(), 0, out);
        r.push(31, 7, false, m.data(), m.size(), 0, out);   // after its last
        ok(out.empty() && r.pending() == 0, "a packet after the frame's last: frame dropped");
        r.push(40, 8, true, m.data(), m.size(), 0, out);
        r.push(41, 8, false, s.data(), s.size(), 0, out);   // last before first
        ok(out.empty() && r.pending() == 0, "last before first: dropped");
    }
    // huge: a frame that never ends, and many frames held at once
    {
        Vp8Reassembler r;
        std::vector<Bytes> out;
        Bytes s = pattern(1100, 11), m = pattern(1100, 12);
        s[0] = 0x90; s[1] = 0x80; s[2] = 0x01;
        m[0] = 0x80; m[1] = 0x80; m[2] = 0x01;
        for (int i = 0; i < 6000; i++) {
            r.push((uint16_t)i, 99, false, i ? m.data() : s.data(), 1100, 0, out);
            if (r.pending_bytes() > VP8_MAX_FRAME_BYTES) break;
        }
        ok(r.pending_bytes() <= VP8_MAX_FRAME_BYTES && r.stats.oversize >= 1, "a frame without end: cut at the limits");
        Vp8Reassembler r2;
        for (int i = 0; i < 20000; i++) r2.push((uint16_t)(i * 2), (uint32_t)i, false, m.data(), 1100, 0, out);
        ok(r2.pending() <= VP8_MAX_PENDING && r2.pending_bytes() <= VP8_MAX_PENDING_BYTES, "many incomplete frames: bounded");
        Vp8Reassembler r3;
        for (int i = 0; i < 20000; i++) r3.push((uint16_t)i, (uint32_t)(i % 8), false, m.data(), 1100, 0, out);
        ok(r3.pending_bytes() <= VP8_MAX_PENDING_BYTES, "a few huge incomplete frames: bounded in bytes");
    }
    // random garbage, then a real frame still goes through
    {
        Vp8Reassembler r;
        std::mt19937 g(42);
        std::vector<Bytes> out;
        size_t maxp = 0, maxb = 0;
        double now = 0;
        for (int i = 0; i < 300000; i++) {
            size_t n = g() % 40;
            Bytes p(n);
            for (auto &x : p) x = (uint8_t)g();
            if (n && g() % 3 == 0) p[0] |= 0x10;
            now += (g() % 5) * 0.5;
            r.push((uint16_t)(g() % 300), g() % 6, g() % 4 == 0, p.data(), p.size(), now, out);
            maxp = std::max(maxp, r.pending());
            maxb = std::max(maxb, r.pending_bytes());
            for (auto &f : out) maxb = std::max(maxb, f.size());
            out.clear();
        }
        ok(maxp <= VP8_MAX_PENDING && maxb <= VP8_MAX_PENDING_BYTES, "300000 random packets: bounded, no crash");
        r.reset();
        Bytes a = pattern(9000, 13);
        auto res = feed(r, packets(a, 5, 123456), now + 1);
        ok(res.size() == 1 && res[0] == a, "after reset, a real frame goes through");
    }
    std::printf("vp8-test: %d passed, %d failed\n", passes, fails);
    return fails ? 1 : 0;
}
