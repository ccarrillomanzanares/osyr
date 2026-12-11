// osyr-call-rtc: the media side of an OSYR private call (docs/CALLS-PLAN.md 4.3.1, 5.4).
//
// WPE WebKit has no working Encoded Transform, so on the OSYR desktop the voice does not go through the call
// page: this helper does WebRTC (libdatachannel: ICE, DTLS-SRTP), Opus, the frame sealing of plan 5.4 (OpenSSL
// AES-256-GCM, padded to 128 bytes inside the AEAD: the same bytes as callcrypto.js) and a playout
// buffer. It interoperates with the page in any browser. The handshake, the check code and the sealing of the signalling stay in OSYR's Python
// (osyr/call/callcrypto.py, osyr/call/rtc.py): this program never sees the link secret, and gets only the two
// media keys, on its standard input.
//
// Group calls (several connections, sender keys, a mixer): groupcall.cpp, chosen by a first line {"op":"group"}.
// 1:1 video (docs/VIDEO-CALLS-PLAN.md 5, 8.2): video.cpp (libvpx VP8 encoder), videocrypt.cpp (sealing), vp8rtp.cpp
// (RTP). This process holds the keys, so it never decodes the other side's video: it opens each frame and passes it,
// still encoded, to --view-fd; osyr-call-view decodes it inside its own sandbox.
//
// Protocol: one JSON object per line. In (stdin):
//   {"op":"keys","send":{"key":hex32,"salt":hex12},"recv":{...}}   first; nothing starts without it
//   {"op":"start","role":"offer"|"answer","ice":["stun:host:port", ...],"rejoin":bool,"relay":bool,"video":bool}
//                                rejoin: a failed path is reported as a state, not an error (OSYR's Python makes a
//                                new leg or ends the call); relay: TURN candidates only (tests, and later D10)
//                                video (default false = voice only, as before): the offer adds mid "1" camera and
//                                mid "2" screen, sendrecv, VP8 only, rtcp-fb nack / nack pli / ccm fir, no header
//                                extension; an answer takes the offer's 1st video m-line as the camera, the 2nd as
//                                the screen. Without video (and for any other m-line) the answer says inactive
//                                (VP8 only) or rejects it: never the offer's own codecs or extensions.
//   {"op":"restart","ice":[..]}  (rejoin only) a new leg, plan 5.8: the connection is made again with the same role
//                                and keys; the frame counters go on (never restarted under the same key)
//   {"op":"signal","m":M}        M = the page's signalling message: {"t":"sdp","d":{"type","sdp"}} or
//                                {"t":"ice","c":{"candidate","sdpMid",...}}
//   {"op":"mute","on":true|false}
//   {"op":"video","track":"camera"|"screen","on":true,"source":S}   {"op":"video","track":..,"on":false}
//                                (calls started with video) turns a track on or off, no renegotiation. S = "fd:N":
//                                raw frames from the inherited fd N (N >= 3), each u32le width, u32le height, then
//                                w*h*3/2 bytes of I420 (even sizes, at most 1920x1080; else video_error source); the
//                                fd stays open when off, a later "on" reads on from a frame boundary. Test builds
//                                only: S = "test:RRGGBB", a flat colour with a small moving square. Camera 640x360
//                                (another source size is scaled) 15 fps CBR 300 kbit/s; screen its own size 5 fps CBR
//                                800 kbit/s; a fixed frame rate (no new frame: the last again); VP8 realtime, error
//                                resilient, key frame every 10 s and on PLI/FIR. Sent only after the guard and on a
//                                track the other side receives; each frame sealed whole (videocrypt.hpp), then cut
//                                into RFC 7741 packets.
//   {"op":"keyframe","track":"camera"|"screen"}   asks the other side for a key frame of that track now (PLI):
//                                OSYR's Python sends it when the viewer (re)starts, which can decode only from one.
//   {"op":"stop"}                (end of input also stops)
// Out (stdout):
//   {"ev":"hello","version":".."}                {"ev":"signal","m":M}  (to seal and send to the other side)
//   {"ev":"state","s":"connecting|connected|disconnected|failed|closed"}   (also "disconnected" when no packet came
//                                for QUIET_MS on a connected path, and "connected" again when packets come back)
//   {"ev":"guard","ok":true}     the microphone is live: our frames are sealed and the other side's arrive
//   {"ev":"video","track":"camera"|"screen","dir":"send"|"recv","on":bool}   send on: our first frame of the track
//                                went out; off: turned off or failed. recv on: the first opened frame; off: none for 3 s
//   {"ev":"video_error","track":..,"why":"source|encoder","detail":".."}   that track's sending stops; the voice goes
//                                on. Also for a video op in a call without video (why "source").
//   {"ev":"stats",...}           every second once connected (counts only; rtp_ext = packets that came with an RTP
//                                header extension, ext_ids = the RFC 8285 ids seen in them: a test maps them to the
//                                URIs of the SDP to check that no audio-level extension arrives, which would tell
//                                anyone on the path who talks when. The helper itself never offers or answers any.)
//                                With video: "video":{"camera":{..},"screen":{..}}, each with sent, keyframes,
//                                sizes_min/sizes_max (sealed ciphertext: bucket + 16), ctr (next frame counter),
//                                seal_fail, sending; rx_frames (reassembled), opened, dropped (incomplete, refused,
//                                waiting for a key frame), rx_keyframes, key_asks (PLIs sent), rx_packets,
//                                incomplete, drops {bad,replay,old,nokey}, receiving; with --view-fd also to_view
//                                and view_lost (frames written to the viewer's fd, and lost to a slow reader).
//   Command line --view-fd N: each opened frame, still encoded, is written to fd N as u8 track (1 camera, 2 screen),
//                                u32le length (at most 4 MiB), the VP8 frame; length 0 = that track stopped (3 s
//                                without a frame). It starts at a key frame; non-blocking (a slow reader loses frames
//                                up to the next key frame, the network never waits). The helper never decodes video:
//                                the viewer does (osyr-call-view, in its sandbox).
//   {"ev":"error","why":"bad_input|no_keys|audio|ice_failed|no_frames|internal","detail":".."}
//                                (ice_failed only without rejoin)
//   {"ev":"ended","why":".."}    last line; the exit status is 0 for a normal stop, 1 after an error
// Reconnect (restart): the video sealers and the opener stay with their counters, as the voice's; the new leg's video
// tracks ask for a key frame both ways (PLI from the receiver, a forced key frame when the track opens).
// Guard (plan 4.3.1, the same as the page): the microphone's sound is replaced by silence (still encoded and
// sealed) until 5 frames have been sealed and sent and at least one frame of the other side has arrived; if
// that has not happened 3 s after "connected", the call stops with no_frames. Nothing ever leaves unsealed:
// a frame that cannot be sealed is not sent; a frame that does not open is dropped (silence).
// Logs: libdatachannel's to stderr at warning level or above (--verbose for debug); never keys.
// Hardening at start (main): no_new_privs, no core dump (RLIMIT_CORE 0: a dump would hold the keys), at most
// NOFILE_MAX descriptors and AS_MAX bytes of address space.

#include "audio.hpp"
#include "groupcall.hpp"
#include "io.hpp"
#include "framecrypt.hpp"
#include "playout.hpp"
#include "rtp.hpp"
#include "video.hpp"

#include <nlohmann/json.hpp>
#include <opus.h>
#include <openssl/crypto.h>
#include <openssl/rand.h>
#include <rtc/rtc.hpp>

#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <unistd.h>

#include <atomic>
#include <chrono>
#include <cstring>
#include <iostream>
#include <mutex>
#include <thread>

using namespace osyr;


#ifndef OSYR_RTC_VERSION
#define OSYR_RTC_VERSION "dev"
#endif

static constexpr int GUARD_SENT = 5;
static constexpr int GUARD_MS = 3000;
static constexpr double QUIET_MS = 2500;            // connected, yet no packet for this long: "disconnected" (5.8)
static constexpr int BLOCK = Playout::BLOCK;
static constexpr size_t MAX_LINE = 1u << 20;        // one stdin line
static constexpr size_t MAX_SDP = 65536;            // a remote description
static constexpr size_t MAX_PENDING_ICE = 64;       // candidates held until the remote description
static constexpr size_t MAX_REMOTE_ICE = 256;       // remote candidates in all (more are ignored)
static constexpr rlim_t NOFILE_MAX = 512;           // descriptors (sockets of the legs, pipes, pulse)
static constexpr rlim_t AS_MAX = (rlim_t)8 << 30;   // address space: thread stacks and malloc arenas are reserved,
                                                    // not used (a video call: VmPeak 1.7 GiB with 27 threads on 16
                                                    // cores, 64 MB resident); a runaway is stopped

// no_new_privs, no core dump (it would hold the keys), bounded descriptors and address space. Lowered only: a limit
// already below ours stays.
static void harden() {
    prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0);
    struct rlimit z = {0, 0};
    setrlimit(RLIMIT_CORE, &z);
    auto lower = [](int what, rlim_t v) {
        struct rlimit r;
        if (getrlimit(what, &r) != 0) return;
        if (r.rlim_max == RLIM_INFINITY || r.rlim_max > v) r.rlim_max = v;
        if (r.rlim_cur == RLIM_INFINITY || r.rlim_cur > r.rlim_max) r.rlim_cur = r.rlim_max;
        setrlimit(what, &r);
    };
    lower(RLIMIT_NOFILE, NOFILE_MAX);
    lower(RLIMIT_AS, AS_MAX);
}

// (emit, unhex, now_ms: io.hpp)

// ---------- the call ----------

struct Call {
    AudioOptions audio;
    std::atomic<bool> running{true};
    std::atomic<int> exit_code{0};
    std::string end_why = "stopped";
    std::mutex end_m;

    std::unique_ptr<FrameSealer> sealer;
    std::unique_ptr<FrameOpener> opener;
    std::mutex open_m;  // opener (network threads)
    Playout playout;

    std::shared_ptr<rtc::PeerConnection> pc;
    std::shared_ptr<rtc::Track> track;
    std::mutex pc_m;
    std::string role;
    bool rejoin = false, relay = false;
    std::atomic<uint64_t> leg{0};
    std::vector<rtc::IceServer> ice_servers;
    bool remote_set = false;
    std::vector<rtc::Candidate> pending_ice;
    size_t remote_ice = 0;
    int opus_pt = 111;
    uint32_t ssrc = 0;

    std::atomic<bool> connected{false}, guard_ok{false}, muted{false}, quiet{false};
    std::atomic<double> last_rx{0};
    std::atomic<bool> await_media{false};
    std::atomic<double> block_until{0};   // test builds: the media path is "broken" (test_block) until then
    Clock::time_point connected_at;
    std::atomic<uint64_t> sent{0}, opened{0}, dropped{0}, seal_fail{0}, rtp_in{0}, rtp_ext{0};
    std::atomic<uint64_t> ext_seen[4] = {{0}, {0}, {0}, {0}};
    std::atomic<uint64_t> body_min{UINT64_MAX}, body_max{0};  // sealed size after the header (always 144)

    std::thread mic_thread, speaker_thread;

    // --- video (docs/VIDEO-CALLS-PLAN.md; video.hpp). Declared in this order so that the receivers go before the
    // opener and the view they use. ---
    bool video = false;
    std::unique_ptr<ViewOut> view;
    std::unique_ptr<VideoSealer> vsealer[3];          // made with the keys; handed to the senders at start
    std::unique_ptr<VideoOpener> vopener;
    std::mutex vopen_m;
    std::shared_ptr<rtc::Track> vtrack[3];            // this leg's camera (1) and screen (2) tracks; under pc_m
    std::vector<std::shared_ptr<rtc::Track>> idle_tracks;   // m-lines answered inactive or rejected; under pc_m
    std::atomic<bool> peer_takes[3] = {{false}, {false}, {false}};   // this leg's other side receives camera / screen
    std::unique_ptr<VideoSend> vsend[3];
    std::unique_ptr<VideoRecv> vrecv[3];

    void stop(const std::string &why, int code) {
        std::lock_guard<std::mutex> l(end_m);
        if (!running) return;
        end_why = why;
        exit_code = code;
        running = false;
    }
    void error(const std::string &why, const std::string &detail = "") {
        json e = {{"ev", "error"}, {"why", why}};
        if (!detail.empty()) e["detail"] = detail;
        emit(e);
        stop(why, 1);
    }

    json ext_ids() const {
        json v = json::array();
        for (unsigned id = 1; id < 256; id++)
            if (ext_seen[id / 64].load() & ((uint64_t)1 << (id % 64))) v.push_back(id);
        return v;
    }

    // --- media ---
    void on_rtp(const rtc::binary &pkt) {
        auto *b = reinterpret_cast<const uint8_t *>(pkt.data());
        RtpInfo r;
        if (!rtp_payload(b, pkt.size(), opus_pt, r)) return;
        rtp_in++;
        last_rx = now_ms();
        if (await_media.exchange(false)) {   // a new leg carries the other side's voice: connected (5.8)
            quiet = false;
            if (!connected) { connected_at = Clock::now(); connected = true; }
            emit({{"ev", "state"}, {"s", "connected"}});
        } else if (quiet.exchange(false)) emit({{"ev", "state"}, {"s", "connected"}});   // the path came back by itself
        if (b[0] & 0x10) {  // a header extension came: note its ids (they travel outside the payload encryption)
            rtp_ext++;
            rtp_ext_ids(b, pkt.size(), [this](unsigned id) { if (id < 256) ext_seen[id / 64] |= (uint64_t)1 << (id % 64); });
        }
        uint16_t seq = r.seq;
        uint32_t ts = r.ts;
        size_t h = r.off, end = r.end;
        Bytes frame;
        bool ok;
        {
            std::lock_guard<std::mutex> l(open_m);
            if (!opener) return;
            ok = opener->open(b + h, end - h, frame);
        }
        if (ok) { opened++; playout.push(seq, ts, std::move(frame), now_ms()); }
        else dropped++;
        check_guard();
    }

    void check_guard() {  // (network and microphone threads: said once)
        if (!guard_ok && sent >= GUARD_SENT && opened + dropped >= 1 && !guard_ok.exchange(true))
            emit({{"ev", "guard"}, {"ok", true}});
    }

    void mic_loop() {
        std::unique_ptr<AudioIn> in;
        try { in = open_audio_in(audio); } catch (const std::exception &e) { return error("audio", e.what()); }
        int err = 0;
        OpusEncoder *enc = opus_encoder_create(48000, 1, OPUS_APPLICATION_VOIP, &err);
        if (err != OPUS_OK) return error("internal", "opus encoder");
        opus_encoder_ctl(enc, OPUS_SET_BITRATE(32000));
        opus_encoder_ctl(enc, OPUS_SET_INBAND_FEC(1));
        opus_encoder_ctl(enc, OPUS_SET_PACKET_LOSS_PERC(10));
        opus_encoder_ctl(enc, OPUS_SET_COMPLEXITY(5));
        opus_encoder_ctl(enc, OPUS_SET_VBR(0));  // constant bitrate, no DTX (plan 7.3: no size leak)
        opus_encoder_ctl(enc, OPUS_SET_DTX(0));
        int16_t pcm[BLOCK], zero[BLOCK] = {0};
        uint8_t opus[1500];
        uint32_t ts;
        if (RAND_bytes(reinterpret_cast<unsigned char *>(&ts), sizeof ts) != 1) { opus_encoder_destroy(enc); return error("internal", "random"); }
        Bytes sealed;
        while (running) {
            if (!in->read(pcm, BLOCK)) { error("audio", "microphone read"); break; }
            ts += BLOCK;
            std::shared_ptr<rtc::Track> t;
            { std::lock_guard<std::mutex> l(pc_m); t = track; }
            if (!t || !t->isOpen() || now_ms() < block_until) continue;
            const int16_t *src = (guard_ok && !muted) ? pcm : zero;
            int n = opus_encode(enc, src, BLOCK, opus, sizeof opus);
            if (n < 0) continue;
            if (!sealer->seal(opus, (size_t)n, sealed)) { seal_fail++; continue; }  // never sent unsealed
            try {
                t->sendFrame(reinterpret_cast<const rtc::byte *>(sealed.data()), sealed.size(), rtc::FrameInfo(ts));
                sent++;
                uint64_t kid, ctr;
                size_t hl;
                if (parse_frame_header(sealed.data(), sealed.size(), kid, ctr, hl)) {
                    uint64_t body = sealed.size() - hl;
                    if (body < body_min) body_min = body;
                    if (body > body_max) body_max = body;
                }
            } catch (const std::exception &) { /* closing */ }
            check_guard();
        }
        opus_encoder_destroy(enc);
    }

    void speaker_loop() {
        std::unique_ptr<AudioOut> out;
        try { out = open_audio_out(audio); } catch (const std::exception &e) { return error("audio", e.what()); }
        int16_t pcm[BLOCK];
        while (running) {
            playout.pull(pcm);
            if (!out->write(pcm, BLOCK)) { error("audio", "loudspeaker write"); break; }
        }
    }

    // --- WebRTC ---
    void setup_track(std::shared_ptr<rtc::Track> t) {
        auto cfg = std::make_shared<rtc::RtpPacketizationConfig>(ssrc, "osyr-call", (uint8_t)opus_pt,
                                                                 rtc::OpusRtpPacketizer::DefaultClockRate);
        auto pack = std::make_shared<rtc::OpusRtpPacketizer>(cfg);
        pack->addToChain(std::make_shared<rtc::RtcpSrReporter>(cfg));
        pack->addToChain(std::make_shared<rtc::RtcpReceivingSession>());
        t->setMediaHandler(pack);
        const uint64_t my_leg = leg;
        t->onMessage([this, my_leg](rtc::binary b) {
            if (!running || my_leg != leg || now_ms() < block_until) return;   // (an old leg's last packets)
            try { on_rtp(b); } catch (const std::exception &) { dropped++; }  // (never out through libdatachannel)
        }, nullptr);
        std::lock_guard<std::mutex> l(pc_m);
        track = t;
    }

    rtc::Description::Audio audio_desc(const std::string &mid, const std::string &fmtp) {
        rtc::Description::Audio a(mid, rtc::Description::Direction::SendRecv);
        a.addOpusCodec(opus_pt, fmtp);
        a.addSSRC(ssrc, std::string("osyr-call"), std::string("osyr"), std::string("osyr-voice"));
        return a;
    }

    // One video track of this leg: our VP8 handlers; a new leg asks for a key frame both ways (plan 8.3).
    void setup_video_track(int t, std::shared_ptr<rtc::Track> tr, int pt, uint32_t vssrc) {
        tr->setMediaHandler(video_handlers(vssrc, pt, [this, t]() { if (vsend[t]) vsend[t]->request_key(); }));
        tr->onOpen([this, t]() { if (vsend[t]) vsend[t]->request_key(); });
        const uint64_t my_leg = leg;
        tr->onMessage([this, my_leg, t](rtc::binary b) {
            if (!running || my_leg != leg || now_ms() < block_until || !vrecv[t]) return;
            try { vrecv[t]->on_rtp(reinterpret_cast<const uint8_t *>(b.data()), b.size()); } catch (const std::exception &) {}
        }, nullptr);
        vrecv[t]->set_track(tr, pt);
        std::lock_guard<std::mutex> l(pc_m);
        vtrack[t] = tr;
    }

    // VP8 only, no header extension, NACK / PLI / FIR feedback
    static rtc::Description::Video video_desc(const std::string &mid, int t, int pt, uint32_t vssrc,
                                              rtc::Description::Direction dir) {
        rtc::Description::Video v(mid, dir);
        rtc::Description::Media::RtpMap map(std::to_string(pt) + " VP8/90000");
        map.addFeedback("nack");
        map.addFeedback("nack pli");
        map.addFeedback("ccm fir");
        v.addRtpMap(map);
        if (dir == rtc::Description::Direction::SendRecv || dir == rtc::Description::Direction::SendOnly)
            v.addSSRC(vssrc, std::string("osyr-call"), std::string("osyr"), std::string(t == 1 ? "osyr-camera" : "osyr-screen"));
        return v;
    }

    static uint32_t random32() {
        uint32_t v = 0;
        if (RAND_bytes(reinterpret_cast<unsigned char *>(&v), sizeof v) != 1) throw std::runtime_error("random");
        return v;
    }

    // an m-line we do not use: never left to libdatachannel (it would answer it with the offer's own codecs and
    // extensions and keep a track nobody reads)
    void idle_track(std::shared_ptr<rtc::Track> tr) {
        tr->onMessage([](rtc::binary) {}, nullptr);
        std::lock_guard<std::mutex> l(pc_m);
        idle_tracks.push_back(tr);
    }

    void start(const json &j) {
        if (!sealer || !opener) return error("no_keys");
        if (pc) return error("bad_input", "started twice");
        role = j.value("role", "");
        if (role != "offer" && role != "answer") return error("bad_input", "role");
        rejoin = j.value("rejoin", false);
        relay = j.value("relay", false);
        video = j.value("video", false);
        if (!read_ice(j)) return;
        if (video) {
            for (int t = 1; t <= 2; t++) {
                vsend[t] = std::make_unique<VideoSend>(t, std::move(vsealer[t]),
                    [this, t]() { std::lock_guard<std::mutex> l(pc_m); return vtrack[t]; },
                    [this, t]() { return guard_ok && peer_takes[t] && now_ms() >= block_until; });   // never before the voice guard
                vrecv[t] = std::make_unique<VideoRecv>(t, vopener.get(), &vopen_m, view.get());
            }
        }
        make_pc();
        mic_thread = std::thread(&Call::mic_loop, this);
        speaker_thread = std::thread(&Call::speaker_loop, this);
    }

    bool read_ice(const json &j) {
        ice_servers.clear();
        if (j.contains("ice")) {
            if (!j["ice"].is_array() || j["ice"].size() > 8) { error("bad_input", "ice"); return false; }
            for (auto &u : j["ice"]) {
                if (!u.is_string()) { error("bad_input", "ice"); return false; }
                try { ice_servers.emplace_back(u.get<std::string>()); } catch (const std::exception &) { error("bad_input", "ice server"); return false; }
            }
        }
        return true;
    }

    // One PeerConnection per leg (plan 5.8): a new leg replaces it after the path broke; the sealer, the opener and
    // their counters stay (a frame counter never restarts under the same key), so do the microphone and speaker.
    void make_pc() {
        rtc::Configuration c;
        c.iceServers = ice_servers;
        if (relay) c.iceTransportPolicy = rtc::TransportPolicy::Relay;
        uint32_t s2;
        if (RAND_bytes(reinterpret_cast<unsigned char *>(&s2), sizeof s2) != 1) return error("internal", "random");
        ssrc = s2;
        auto p = std::make_shared<rtc::PeerConnection>(c);
        const uint64_t my_leg = leg;
        p->onLocalDescription([](rtc::Description d) {
            emit({{"ev", "signal"}, {"m", {{"t", "sdp"}, {"d", {{"type", d.typeString()}, {"sdp", std::string(d)}}}}}});
        });
        p->onLocalCandidate([](rtc::Candidate cand) {
            emit({{"ev", "signal"}, {"m", {{"t", "ice"}, {"c", {{"candidate", cand.candidate()}, {"sdpMid", cand.mid()}, {"sdpMLineIndex", 0}}}}}});
        });
        p->onStateChange([this, my_leg](rtc::PeerConnection::State s) {
            if (my_leg != leg) return;   // an old leg closing
            if (s == rtc::PeerConnection::State::Connected && my_leg > 0) {
                // a later leg counts as connected only once the other side's packets arrive on it (5.8)
                last_rx = now_ms();
                await_media = true;
                return;
            }
            const char *name = "connecting";
            switch (s) {
            case rtc::PeerConnection::State::New: name = "new"; break;
            case rtc::PeerConnection::State::Connecting: name = "connecting"; break;
            case rtc::PeerConnection::State::Connected: name = "connected"; break;
            case rtc::PeerConnection::State::Disconnected: name = "disconnected"; break;
            case rtc::PeerConnection::State::Failed: name = "failed"; break;
            case rtc::PeerConnection::State::Closed: name = "closed"; break;
            }
            emit({{"ev", "state"}, {"s", name}});
            if (s == rtc::PeerConnection::State::Connected && !connected) {
                connected_at = Clock::now();
                connected = true;
            } else if (s == rtc::PeerConnection::State::Failed && !rejoin) error("ice_failed");
            // (with rejoin, OSYR's Python decides: a new leg, or the end when its window is over)
        });
        { std::lock_guard<std::mutex> l(pc_m); pc = p; }
        if (role == "offer") {
            setup_track(pc->addTrack(audio_desc("0", "minptime=10;useinbandfec=1;cbr=1;usedtx=0")));
            if (video) {   // mid 1 camera, mid 2 screen; the same m-lines on every leg
                for (int t = 1; t <= 2; t++) {
                    uint32_t vs = random32();
                    setup_video_track(t, pc->addTrack(video_desc(std::to_string(t), t, 96, vs, rtc::Description::Direction::SendRecv)), 96, vs);
                }
            }
            pc->setLocalDescription(rtc::Description::Type::Offer);
        }
    }

    // {"op":"restart"}: the path broke; close this leg's connection and make the next one with the same role (the
    // offerer offers again at once, the answerer waits for the new offer). Only after a start with "rejoin".
    void restart(const json &j) {
        if (!pc) return error("bad_input", "restart before start");
        if (!rejoin) return error("bad_input", "restart without rejoin");
        if (j.contains("ice") && !read_ice(j)) return;
        std::shared_ptr<rtc::PeerConnection> old;
        {
            std::lock_guard<std::mutex> l(pc_m);
            track.reset();
            for (auto &v : vtrack) v.reset();
            idle_tracks.clear();
            for (auto &p : peer_takes) p = false;   // (until this leg's negotiation says again)
            old = pc;
        }
        leg++;
        if (old) {
            old->onStateChange(nullptr);
            old->onLocalCandidate(nullptr);
            old->onLocalDescription(nullptr);
            old->close();
        }
        remote_set = false;
        pending_ice.clear();
        remote_ice = 0;
        connected = false;     // (the guard's clock starts again at the next "connected")
        last_rx = 0;
        quiet = false;
        await_media = false;
        playout.reset();       // the other side's new connection numbers its packets anew
        make_pc();
    }

    void on_signal(const json &m) {
        if (!pc) return error("bad_input", "signal before start");
        std::string t = m.value("t", "");
        if (t == "sdp") {
            const json &d = m.at("d");
            const std::string &type = d.at("type").get_ref<const std::string &>(), &sdp = d.at("sdp").get_ref<const std::string &>();
            if (sdp.size() > MAX_SDP) return error("bad_input", "sdp too long");
            if (role == "answer" && type == "offer" && !remote_set) {
                rtc::Description remote(sdp, type);
                std::string mid, fmtp = "minptime=10;useinbandfec=1;cbr=1;usedtx=0";
                int pt = -1, audio_index = -1;
                for (int i = 0; i < remote.mediaCount() && pt < 0; i++) {
                    auto v = remote.media(i);
                    if (!std::holds_alternative<rtc::Description::Media *>(v)) continue;
                    auto *media = std::get<rtc::Description::Media *>(v);
                    if (media->type() != "audio") continue;
                    for (int p : media->payloadTypes()) {
                        auto *map = media->rtpMap(p);
                        std::string f = map->format;
                        for (auto &ch : f) ch = (char)tolower(ch);
                        if (f == "opus" && map->clockRate == 48000) { pt = p; mid = media->mid(); audio_index = i; break; }
                    }
                }
                if (pt < 0) return error("bad_input", "the offer has no Opus audio");
                opus_pt = pt;
                setup_track(pc->addTrack(audio_desc(mid, fmtp)));  // our answer: Opus only, send and receive
                // Every other m-line gets a track of ours, so the answer is ours: the 1st video m-line is the
                // camera, the 2nd the screen (VP8, the offer's payload type, our own feedback and no extension)
                // when this call has video; else, and for anything more, inactive (rejected without VP8).
                int vi = 0;
                for (int i = 0; i < remote.mediaCount(); i++) {
                    auto v = remote.media(i);
                    if (i == audio_index || !std::holds_alternative<rtc::Description::Media *>(v)) continue;
                    auto *media = std::get<rtc::Description::Media *>(v);
                    if (media->mid().empty() || media->mid().size() > 32) return error("bad_input", "mid");
                    if (media->type() != "video") {
                        rtc::Description::Audio a(media->mid(), rtc::Description::Direction::Inactive);
                        a.markRemoved();
                        idle_track(pc->addTrack(a));
                        continue;
                    }
                    int t = ++vi, vp8 = -1;
                    for (int p : media->payloadTypes()) {
                        auto *map = media->rtpMap(p);
                        std::string f = map->format;
                        for (auto &ch : f) ch = (char)tolower(ch);
                        if (f == "vp8" && map->clockRate == 90000) { vp8 = p; break; }
                    }
                    using D = rtc::Description::Direction;
                    D dir = D::Inactive;
                    switch (media->direction()) {
                    case D::SendRecv: case D::Unknown: dir = D::SendRecv; break;
                    case D::SendOnly: dir = D::RecvOnly; break;
                    case D::RecvOnly: dir = D::SendOnly; break;
                    default: dir = D::Inactive; break;
                    }
                    if (video && t <= 2 && vp8 >= 0 && vp8 < 128 && dir != D::Inactive) {
                        uint32_t vs = random32();
                        setup_video_track(t, pc->addTrack(video_desc(media->mid(), t, vp8, vs, dir)), vp8, vs);
                        peer_takes[t] = dir == D::SendRecv || dir == D::SendOnly;
                    } else if (vp8 >= 0 && vp8 < 128) {
                        idle_track(pc->addTrack(video_desc(media->mid(), t, vp8, 0, D::Inactive)));
                    } else {
                        rtc::Description::Video r(media->mid(), D::Inactive);
                        r.markRemoved();
                        idle_track(pc->addTrack(r));
                    }
                }
                pc->setRemoteDescription(remote);                   // answers by itself
            } else if (role == "offer" && type == "answer" && !remote_set) {
                rtc::Description remote(sdp, type);
                // our video goes only where the answer takes it (an older side answers our m-lines inactive)
                for (int i = 0; i < remote.mediaCount(); i++) {
                    auto v = remote.media(i);
                    if (!std::holds_alternative<rtc::Description::Media *>(v)) continue;
                    auto *media = std::get<rtc::Description::Media *>(v);
                    int t = media->mid() == "1" ? 1 : media->mid() == "2" ? 2 : 0;
                    auto d = media->direction();
                    if (t && media->type() == "video" && !media->isRemoved())
                        peer_takes[t] = d == rtc::Description::Direction::SendRecv || d == rtc::Description::Direction::RecvOnly;
                }
                pc->setRemoteDescription(remote);
            } else return error("bad_input", "unexpected sdp");
            remote_set = true;
            for (auto &c : pending_ice) add_candidate(c);
            pending_ice.clear();
        } else if (t == "ice") {
            const json &c = m.at("c");
            std::string cand = c.value("candidate", ""), mid = c.value("sdpMid", "0");
            if (cand.empty()) return;  // end of candidates
            if (cand.size() > 1024 || mid.size() > 64) return;  // nothing real is that long: skip it
            try {
                rtc::Candidate rc(cand, mid);
                if (remote_set) add_candidate(rc);
                else if (pending_ice.size() < MAX_PENDING_ICE) pending_ice.push_back(rc);
            } catch (const std::exception &) { /* a candidate we cannot use (e.g. mDNS): skip it */ }
        } else return error("bad_input", "signal type");
    }

    // {"op":"video","track":"camera"|"screen","on":true,"source":S} / {..."on":false}
    void on_video(const json &j) {
        std::string tn = j.value("track", "");
        int t = tn == "camera" ? 1 : tn == "screen" ? 2 : 0;
        if (!t) return error("bad_input", "video track");
        if (!j.contains("on") || !j["on"].is_boolean()) return error("bad_input", "video on");
        if (!vsend[t]) {   // (not an error of the call: the voice goes on)
            emit({{"ev", "video_error"}, {"track", tn}, {"why", "source"}, {"detail", pc ? "no video in this call" : "before start"}});
            return;
        }
        if (!j["on"].get<bool>()) return vsend[t]->off();
        std::string detail;
        if (!vsend[t]->on(j.value("source", ""), detail))
            emit({{"ev", "video_error"}, {"track", tn}, {"why", "source"}, {"detail", detail}});
    }

    void add_candidate(const rtc::Candidate &c) {
        if (remote_ice >= MAX_REMOTE_ICE) return;
        remote_ice++;
        try { pc->addRemoteCandidate(c); } catch (const std::exception &) {}
    }

    void on_line(const std::string &line) {
        json j;
        try { j = json::parse(line); } catch (const std::exception &) { return error("bad_input", "not JSON"); }
        if (!j.is_object()) return error("bad_input", "not an object");
        std::string op = j.value("op", "");
        try {
            if (op == "keys") {
                if (sealer) return error("bad_input", "keys twice");
                Bytes sk, ss, rk, rs;
                // (references, not copies: no stray copy of a key is left in freed memory)
                auto field = [&](const char *k, const char *f) -> const std::string & { return j.at(k).at(f).get_ref<const std::string &>(); };
                bool ok = unhex(field("send", "key"), 32, sk) && unhex(field("send", "salt"), 12, ss) &&
                          unhex(field("recv", "key"), 32, rk) && unhex(field("recv", "salt"), 12, rs);
                if (ok) {
                    sealer = std::make_unique<FrameSealer>(sk, ss);
                    opener = std::make_unique<FrameOpener>(rk, rs);
                    // video track keys derive from the same direction keys (VIDEO-CALLS-PLAN 5.1); made now, used
                    // only if the call starts with video
                    vsealer[1] = std::make_unique<VideoSealer>(sk, 1);
                    vsealer[2] = std::make_unique<VideoSealer>(sk, 2);
                    vopener = std::make_unique<VideoOpener>(rk);
                }
                wipe(sk); wipe(ss); wipe(rk); wipe(rs);
                // the JSON text held the keys too
                for (auto &k : {"send", "recv"}) for (auto &f : {"key", "salt"}) {
                    auto &s = j.at(k).at(f).get_ref<std::string &>();
                    OPENSSL_cleanse(s.data(), s.size());
                }
                if (!ok) return error("bad_input", "keys");
            } else if (op == "start") start(j);
            else if (op == "restart") restart(j);
#ifdef OSYR_RTC_TEST_HOOKS
            else if (op == "test_block") block_until = now_ms() + j.value("ms", 1e12);   // every leg until then
            else if (op == "test_garbage") {   // the next n frames of our track are random bytes (sealed as usual)
                int t = j.value("track", "") == "screen" ? 2 : 1;
                if (vsend[t]) vsend[t]->test_garbage(j.value("n", 10));
            }
#endif
            else if (op == "signal") on_signal(j.at("m"));
            else if (op == "video") on_video(j);
            else if (op == "keyframe") {
                std::string tn = j.value("track", "");
                int t = tn == "camera" ? 1 : tn == "screen" ? 2 : 0;
                if (!t) return error("bad_input", "keyframe track");
                if (vrecv[t]) vrecv[t]->request_key();   // (a call without video: nothing to ask)
            }
            else if (op == "mute") muted = j.value("on", true);
            else if (op == "stop") stop("stopped", exit_code);
            else error("bad_input", "op");
        } catch (const std::exception &e) {
            error("bad_input", op);
        }
    }

    void tick() {  // every ~100 ms on the main thread
        // Voice is CBR without DTX both ways (silence and mute are frames too), so a connected path without a packet
        // for QUIET_MS is broken: said at once as "disconnected" (libjuice itself says "failed" only after its 30 s
        // consent timeout), so that OSYR can start a new leg (plan 5.8). Packets again: "connected".
        if ((connected || await_media) && last_rx > 0 && now_ms() - last_rx > QUIET_MS && !quiet.exchange(true))
            emit({{"ev", "state"}, {"s", "disconnected"}});
        if (connected && !guard_ok && Clock::now() - connected_at > std::chrono::milliseconds(GUARD_MS))
            return error("no_frames");
        for (int t = 1; t <= 2; t++) if (vrecv[t]) vrecv[t]->tick(now_ms());
        static Clock::time_point last;
        if (connected && Clock::now() - last >= std::chrono::seconds(1)) {
            last = Clock::now();
            DropCounts d;
            { std::lock_guard<std::mutex> l(open_m); if (opener) d = opener->dropped; }
            PlayoutStats p = playout.stats();
            json st = {{"ev", "stats"}, {"sent", (uint64_t)sent}, {"opened", (uint64_t)opened}, {"dropped", (uint64_t)dropped},
                  {"drops", {{"bad", d.bad}, {"replay", d.replay}, {"old", d.old}, {"epoch", d.epoch}}},
                  {"seal_fail", (uint64_t)seal_fail}, {"rtp_in", (uint64_t)rtp_in}, {"rtp_ext", (uint64_t)rtp_ext}, {"ext_ids", ext_ids()},
                  {"sealed_body", {sent ? (uint64_t)body_min : 0, (uint64_t)body_max}},
                  {"playout", {{"played", p.played}, {"fec", p.fec}, {"plc", p.plc}, {"late", p.late}, {"trimmed", p.trimmed},
                               {"underruns", p.underruns}, {"target_ms", p.target * 20}, {"depth", p.depth},
                               {"jitter_ms", (int)(p.jitter_ms + 0.5)}}},
                  {"guard", (bool)guard_ok}, {"muted", (bool)muted}};
            if (video) {
                json v;
                for (int t = 1; t <= 2; t++) {
                    json one = vsend[t]->stats();
                    one.update(vrecv[t]->stats());
                    v[video_track_name(t)] = one;
                }
                st["video"] = v;
            }
            emit(st);
        }
    }

    void finish() {
        running = false;
        for (auto &v : vsend) if (v) v->off();
        if (mic_thread.joinable()) mic_thread.join();
        if (speaker_thread.joinable()) speaker_thread.join();
        std::shared_ptr<rtc::PeerConnection> p;
        { std::lock_guard<std::mutex> l(pc_m); track.reset(); for (auto &v : vtrack) v.reset(); idle_tracks.clear(); p = pc; }
        if (p) { p->onStateChange(nullptr); p->close(); }
        pc.reset();
        for (auto &v : vsend) v.reset();   // (the receivers stay until the end: a callback may still be running)
        sealer.reset();
        std::lock_guard<std::mutex> l(open_m);
        opener.reset();
    }
};

static void usage() {
    std::cerr << "usage: osyr-call-rtc [--audio pulse|file] [--mic DEV] [--speaker DEV]\n"
                 "                     [--in FILE.s16] [--tone HZ] [--out FILE.s16] [--view-fd N] [--verbose]\n"
                 "Media side of an OSYR private call; driven over stdin/stdout JSON lines (see the source).\n";
}

int main(int argc, char **argv) {
    harden();
    Call call;
    bool verbose = false;
#ifdef OSYR_RTC_PULSE
    call.audio.backend = "pulse";
#else
    call.audio.backend = "file";
#endif
    for (int i = 1; i < argc; i++) {
        std::string a = argv[i];
        auto val = [&]() -> std::string { if (i + 1 >= argc) { usage(); std::exit(2); } return argv[++i]; };
        if (a == "--audio") call.audio.backend = val();
        else if (a == "--mic") call.audio.mic = val();
        else if (a == "--speaker") call.audio.speaker = val();
        else if (a == "--in") call.audio.in_file = val();
        else if (a == "--out") call.audio.out_file = val();
        else if (a == "--tone") call.audio.tone_hz = std::atof(val().c_str());
        else if (a == "--verbose") verbose = true;
        else if (a == "--view-fd") {
            std::string v = val();
            int fd = v.size() <= 6 && !v.empty() && v.find_first_not_of("0123456789") == std::string::npos ? std::stoi(v) : -1;
            if (fd < 3 || fcntl(fd, F_GETFD) < 0) { std::cerr << "--view-fd: not an open descriptor\n"; return 2; }
            signal(SIGPIPE, SIG_IGN);   // a viewer that goes away must not end the call
            call.view = std::make_unique<ViewOut>(fd);
        }
        else if (a == "--version") { std::cout << OSYR_RTC_VERSION << "\n"; return 0; }
        else { usage(); return 2; }
    }
    // libdatachannel's log goes to stderr (its default console writer would mix it into the JSON on stdout)
    rtc::InitLogger(verbose ? rtc::LogLevel::Debug : rtc::LogLevel::Warning,
                    [](rtc::LogLevel, std::string message) { std::cerr << message << std::endl; });
    emit({{"ev", "hello"}, {"version", OSYR_RTC_VERSION}});

    // The first line decides the mode: {"op":"group",...} = a group call (groupcall.cpp), anything else 1:1.
    std::unique_ptr<GroupHandler> group;
    bool decided = false;
    auto alive = [&]() { return group ? group->running() : (bool)call.running; };
    auto failed = [&](const std::string &why, const std::string &detail) {
        if (group) group->error(why, detail); else call.error(why, detail);
    };
    auto one_line = [&](std::string &line) {
        if (!decided) {
            decided = true;
            json j;
            try { j = json::parse(line); } catch (const std::exception &) { j = nullptr; }
            if (j.is_object() && j.value("op", "") == "group") group = make_group_call(call.audio);
        }
        if (!group) return call.on_line(line);
        json j;
        try { j = json::parse(line); } catch (const std::exception &) { return group->error("bad_input", "not JSON"); }
        if (!j.is_object()) return group->error("bad_input", "not an object");
        try { group->on_line(j); } catch (const std::exception &) { group->error("bad_input", j.value("op", "")); }
    };

    std::string buf;
    buf.reserve(MAX_LINE + 65536);  // never reallocated: no stale copy of a line (the keys) is left behind
    static char chunk[65536];
    while (alive()) {
        struct pollfd p = {0, POLLIN, 0};
        int r = poll(&p, 1, 100);
        if (r > 0) {
            ssize_t n = ::read(0, chunk, sizeof chunk);
            if (n <= 0) {
                if (group) group->stop("input closed", group->exit_code()); else call.stop("input closed", call.exit_code);
                break;
            }
            if (buf.size() + (size_t)n > MAX_LINE + 65536) { failed("bad_input", "line too long"); break; }
            buf.append(chunk, (size_t)n);
            OPENSSL_cleanse(chunk, (size_t)n);
            if (buf.find('\n') == std::string::npos && buf.size() > MAX_LINE) { failed("bad_input", "line too long"); break; }
            size_t nl;
            while (alive() && (nl = buf.find('\n')) != std::string::npos) {
                std::string line = buf.substr(0, nl);
                OPENSSL_cleanse(buf.data(), nl);
                buf.erase(0, nl + 1);
                if (!line.empty()) one_line(line);
                OPENSSL_cleanse(line.data(), line.size());
            }
        }
        if (alive()) { if (group) group->tick(); else call.tick(); }
    }
    OPENSSL_cleanse(buf.data(), buf.size());
    int code;
    std::string why;
    if (group) { group->finish(); code = group->exit_code(); why = group->end_why(); }
    else { call.finish(); code = call.exit_code; why = call.end_why; }
    emit({{"ev", "ended"}, {"why", why}});
    // (Cleanup only starts the shutdown: wait for it, or a certificate still being made in its thread pool
    // when a call ends at once crashes the exit)
    rtc::Cleanup().wait_for(std::chrono::seconds(10));
    return code;
}
