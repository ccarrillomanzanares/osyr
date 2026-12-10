// The playout buffer: in-order play, reordering, a lost frame rebuilt by FEC, a burst of losses concealed,
// late and duplicate frames dropped, a buffer that grew too deep trimmed. exit 0 = all passed
#include "playout.hpp"

#include <opus.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <string>
#include <vector>

using namespace osyr;

static int fails = 0, passes = 0;
static void ok(bool c, const std::string &m) {
    if (c) passes++; else { fails++; std::printf("  FAIL %s\n", m.c_str()); }
}

static std::vector<std::vector<uint8_t>> tone_frames(int n) {
    int err;
    OpusEncoder *e = opus_encoder_create(48000, 1, OPUS_APPLICATION_VOIP, &err);
    opus_encoder_ctl(e, OPUS_SET_INBAND_FEC(1));
    opus_encoder_ctl(e, OPUS_SET_PACKET_LOSS_PERC(10));
    opus_encoder_ctl(e, OPUS_SET_BITRATE(32000));
    std::vector<std::vector<uint8_t>> out;
    int16_t pcm[960];
    uint8_t b[1500];
    for (int f = 0; f < n; f++) {
        for (int i = 0; i < 960; i++) pcm[i] = (int16_t)(8000 * std::sin(2 * M_PI * 440 * (f * 960 + i) / 48000.0));
        int k = opus_encode(e, pcm, 960, b, sizeof b);
        out.emplace_back(b, b + k);
    }
    opus_encoder_destroy(e);
    return out;
}

static double rms(const int16_t *p, int n) {
    double s = 0;
    for (int i = 0; i < n; i++) s += (double)p[i] * p[i];
    return std::sqrt(s / n);
}

int main() {
    auto fr = tone_frames(200);
    int16_t pcm[960];
    {
        Playout p;
        p.pull(pcm);
        ok(rms(pcm, 960) == 0, "silence before anything arrives");
        uint16_t base = 65530;  // sequence numbers wrap
        // one frame arrives per 20 ms tick, frame 10 is lost and frames 20/21 arrive swapped
        double loud = 0;
        PlayoutStats mid;
        for (int i = 0; i < 64; i++) {
            if (i < 60) {
                int j = i == 20 ? 21 : i == 21 ? 20 : i;
                if (j != 10) p.push((uint16_t)(base + j), (uint32_t)(j * 960), fr[j], i * 20.0);
            }
            p.pull(pcm);
            if (i > 8 && i < 58) loud += rms(pcm, 960);
            if (i == 57) mid = p.stats();  // before the stream ends
        }
        PlayoutStats s = mid;
        ok(s.fec == 1 && s.plc == 0, "lost frame rebuilt from the next frame's FEC (fec " + std::to_string(s.fec) + ", plc " + std::to_string(s.plc) + ")");
        ok(s.played >= 55 && s.trimmed == 0, "frames played in order across the wrap (" + std::to_string(s.played) + ")");
        ok(loud / 49 > 2000, "the tone comes out (rms " + std::to_string((int)(loud / 49)) + ")");
        p.push((uint16_t)(base + 3), 3 * 960, fr[3], 2000);
        p.push((uint16_t)(base + 70), 70 * 960, fr[70], 2000);
        p.push((uint16_t)(base + 70), 70 * 960, fr[70], 2000);
        s = p.stats();
        ok(s.late == 1 && s.dup == 1, "late and duplicate frames dropped");
    }
    {
        Playout p;
        double t = 0;
        for (int i = 0; i < 40; i++) {  // frames 10 to 19 lost in a row
            if (i < 10 || (i >= 20 && i < 30)) p.push((uint16_t)i, i * 960, fr[i], t);
            t += 20;
            p.pull(pcm);
        }
        PlayoutStats s = p.stats();
        ok(s.plc >= 4 && s.played >= 18, "a burst of losses is concealed, then play resumes (plc " + std::to_string(s.plc) + ", played " + std::to_string(s.played) + ")");
    }
    {
        Playout p;
        double t = 0;
        for (int i = 0; i < 3; i++) p.push((uint16_t)i, i * 960, fr[i], t += 20);
        p.pull(pcm);
        for (int i = 3; i < 40; i++) p.push((uint16_t)i, i * 960, fr[i], t);  // a burst all at once
        p.pull(pcm);
        PlayoutStats s = p.stats();
        ok(s.trimmed > 0 && s.depth <= s.target + 1, "too deep: trimmed back to the target (trimmed " + std::to_string(s.trimmed) + ", depth " + std::to_string(s.depth) + ")");
    }
    {
        Playout p;
        double t = 0;
        // jitter: arrivals alternate early and late by 30 ms
        for (int i = 0; i < 100; i++) p.push((uint16_t)i, i * 960, fr[i], (t += 20) + (i % 2 ? 30 : 0));
        PlayoutStats s = p.stats();
        ok(s.jitter_ms > 10 && s.target > 2, "the target follows the jitter (jitter " + std::to_string((int)s.jitter_ms) + " ms, target " + std::to_string(s.target) + ")");
    }
    {
        Playout p;  // a flood: 3000 frames, never pulled (the other side sends far faster than it should)
        for (int i = 0; i < 3000; i++) p.push((uint16_t)i, i * 960, fr[i % 200], 0);
        PlayoutStats s = p.stats();
        ok(s.depth <= 256, "a flood of frames is bounded (depth " + std::to_string(s.depth) + ")");
    }
    {
        Playout p;  // 120 ms frames sent at the rate of 20 ms ones: the decoded audio must not pile up
        int err;
        OpusEncoder *e = opus_encoder_create(48000, 1, OPUS_APPLICATION_VOIP, &err);
        std::vector<int16_t> in(5760, 1000);
        uint8_t b[4000];
        int k = opus_encode(e, in.data(), 5760, b, sizeof b);
        opus_encoder_destroy(e);
        std::vector<uint8_t> big(b, b + k);
        int most = 0;
        for (int i = 0; i < 300; i++) {
            p.push((uint16_t)i, i * 960, big, i * 20.0);
            p.pull(pcm);
            most = std::max(most, p.stats().fifo);
        }
        ok(k > 0 && most <= 12 * 960, "120 ms frames at 20 ms intervals: decoded audio bounded (" + std::to_string(most) + " samples)");
    }
    std::printf("playout: %d passed, %d failed\n", passes, fails);
    return fails ? 1 : 0;
}
