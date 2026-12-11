// Group voice frames (docs/GROUP-CALLS-PLAN.md 5.3) against tests/group_vectors.json: the same bytes as
// groupcrypto.js and groupcrypto.py (KID, padding to 64, sender key steps, replay, forged KIDs, retired epochs).
// Usage: groupframe-test tests/group_vectors.json      exit 0 = all passed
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

int main(int argc, char **argv) {
    if (argc != 2) { std::fprintf(stderr, "usage: groupframe-test group_vectors.json\n"); return 2; }
    std::ifstream f(argv[1]);
    json v = json::parse(f)["frames"];
    Bytes base = hx(v["base"]), salt = hx(v["salt"]);
    uint32_t slot = v["slot"], epoch = v["epoch"];
    ok(v["pad"].get<size_t>() == GROUP_PAD, "GROUP_PAD = 64");
    ok(hkdf32(base, "osyr-group ratchet v1") == hx(v["ratchet1"]), "ratchet step 1");

    for (auto &k : v["kids"]) {
        uint64_t kid = group_kid(k["slot"], k["epoch"], k["step"]);
        ok(kid == k["kid"].get<uint64_t>(), "kid " + std::to_string(kid));
        ok(frame_header(kid, k["ctr"]) == hx(k["header"]), "header of kid " + std::to_string(kid));
    }
    for (auto &p : v["pads"]) {
        size_t len = p["len"], want = p["padded"];
        Bytes fr(len, 0x33), out, back;
        ok(pad_unit(fr.data(), len, GROUP_PAD, out) && out.size() == want && unpad_unit(out, GROUP_PAD, back) && back == fr,
           "pad " + std::to_string(len));
    }

    // every vector frame: sealed from its counter, opened by a fresh opener
    for (auto &fv : v["frames"]) {
        uint64_t ctr = fv["ctr"];
        Bytes pt = hx(fv["pt"]), want = hx(fv["frame"]), got, out;
        GroupSealer s(slot);
        ok(s.set_key(epoch, base, salt, ctr) && s.seal(pt.data(), pt.size(), got) && got == want, "seal ctr " + std::to_string(ctr));
        GroupOpener op;
        op.add_key(slot, epoch, base, salt);
        uint32_t from = 99;
        bool opened = op.open(want.data(), want.size(), 0, out, from);
        // a fresh opener moves at most one step ahead: steps 0 and 1 open, later ones are "no key"
        if (ctr / GROUP_STEP <= 1) ok(opened && out == pt && from == slot, "open ctr " + std::to_string(ctr));
        else ok(!opened && op.dropped.nokey == 1, "two steps ahead: no key (ctr " + std::to_string(ctr) + ")");
    }

    // in a row: replay, tamper, other slot, other epoch, retired, forgotten
    {
        GroupSealer s(slot);
        s.set_key(epoch, base, salt);
        GroupOpener op;
        op.add_key(slot, epoch, base, salt);
        Bytes pt(60, 7), a, out;
        uint32_t from;
        int good = 0;
        for (int i = 0; i < 10; i++) { s.seal(pt.data(), pt.size(), a); if (op.open(a.data(), a.size(), 0, out, from) && out == pt) good++; }
        ok(good == 10 && a.size() == 80 + 7, "60-byte Opus frames: 80 sealed bytes after the header (" + std::to_string(a.size()) + ")");
        ok(!op.open(a.data(), a.size(), 0, out, from) && op.dropped.replay == 1, "replay dropped");
        s.seal(pt.data(), pt.size(), a);
        Bytes t = a; t.back() ^= 1;
        ok(!op.open(t.data(), t.size(), 0, out, from) && op.dropped.bad == 1, "tampered tag dropped");
        GroupSealer other(slot + 1);
        other.set_key(epoch, base, salt);
        other.seal(pt.data(), pt.size(), a);
        ok(!op.open(a.data(), a.size(), 0, out, from) && op.dropped.nokey == 1, "a slot without a key: no key");
        GroupSealer next(slot);
        next.set_key(epoch + 1, base, salt);
        next.seal(pt.data(), pt.size(), a);
        ok(!op.open(a.data(), a.size(), 0, out, from) && op.dropped.nokey == 2, "an epoch without a key: no key");
        Bytes big(63, 1);
        ok(s.seal(big.data(), big.size(), a) && a.size() > 80 + 7, "(the sealer pads to the next unit; the helper never sends one)");
        // retired: the old epoch opens until the deadline, then never again
        s.seal(pt.data(), pt.size(), a);
        op.retire(epoch + 1, 1000);
        ok(op.open(a.data(), a.size(), 999, out, from), "retired key opens frames in flight");
        s.seal(pt.data(), pt.size(), a);
        ok(!op.open(a.data(), a.size(), 1000, out, from) && op.streams() == 0, "retired key wiped at its deadline");
        op.add_key(slot, epoch, base, salt);
        op.forget(slot);
        ok(op.streams() == 0, "forget drops a slot's keys");
        // a forged step-ahead frame does not move the ratchet
        GroupOpener op2;
        op2.add_key(slot, epoch, base, salt);
        Bytes forged = frame_header(group_kid(slot, epoch, 1), GROUP_STEP);
        forged.resize(forged.size() + 80, 0xaa);
        ok(!op2.open(forged.data(), forged.size(), 0, out, from), "forged next-step frame dropped");
        GroupSealer s2(slot);
        s2.set_key(epoch, base, salt);
        s2.seal(pt.data(), pt.size(), a);
        ok(op2.open(a.data(), a.size(), 0, out, from), "step 0 still opens after a forged step-1 frame");
        // KID step that does not match the counter
        Bytes wrong = frame_header(group_kid(slot, epoch, 1), 5);
        wrong.resize(wrong.size() + 80, 0);
        GroupDrops d0 = op2.dropped;
        ok(!op2.open(wrong.data(), wrong.size(), 0, out, from) && op2.dropped.bad == d0.bad + 1, "KID step != ctr / 2^20: bad");
        GroupSealer none(slot);
        ok(!none.seal(pt.data(), pt.size(), a) && a.empty(), "no key: nothing sealed");
        GroupSealer last(slot);
        last.set_key(epoch, base, salt, GROUP_CTR_MAX - 1);
        ok(last.seal(pt.data(), 1, a) && !last.seal(pt.data(), 1, a), "counter 2^36 refused");
    }
    std::printf("groupframe: %d passed, %d failed\n", passes, fails);
    return fails ? 1 : 0;
}
