// osyr-call-rtc, group mode (docs/GROUP-CALLS-PLAN.md 5.2-5.3 and 8, piece G5).
//
// The group's handshakes, epochs, sender keys and group code are OSYR's Python (osyr/call/groupcrypto.py and
// osyr/call/grouppeer.py, the same protocol as the page's group.js); this helper gets, per epoch and member, only
// the frame key and salt derived from that member's sender key (groupcrypto.frame_keys), never the link secret.
//
// Protocol (JSON lines, as the 1:1 mode in main.cpp). In (stdin):
//   {"op":"group","slot":S}                     first: group mode, this member's slot
//   {"op":"sender_key","slot":S,"epoch":E,"key":hex32,"salt":hex12}
//                       S = this member: the key now sent with (one sealer, every connection); the previous epoch's
//                       receive keys die KEEP_OLD_MS later, and a hold ends. Another S: that member's key of E.
//   {"op":"hold","above":E}  a member left or was removed: send NOTHING until this member's own sender_key of an
//                       epoch above E (a late own key of E or older, which still had the leaver, is ignored: the old
//                       key never seals again); frames dropped meanwhile are counted in "held"
//   {"op":"stats"}      a stats event now (tests)
//   {"op":"forget","slot":S}                    a member left: its keys go at once
//   {"op":"peer","id":P,"role":"offer"|"answer","ice":[..],"relay":true}   a connection to member P (P = its slot);
//                       relay (the default) = iceTransportPolicy relay: only TURN candidates, nobody sees an address
//   {"op":"signal","id":P,"m":M}                M = {"t":"sdp","d":{type,sdp}} or {"t":"ice","c":{candidate,sdpMid}}
//   {"op":"close","id":P}                       that member left, or (plan 5.8) its path broke and a new
//                       connection with the same id follows ("peer" again); close 65536 then "sfu" again = a new
//                       forwarder connection after a network change (never a mesh "peer" after the forwarder)
//   {"op":"sfu","positions":N,"ice":[..]}       G6 (plan 7.6): ONE connection to the forwarder, id SFU_ID (65536):
//                       a sendonly track (this member's voice) and N recvonly tracks ("positions", N <= 31); its
//                       offer comes out as a signal event with id 65536 and its answer goes in the same way. Any
//                       frame on it that opens with a roster member's key (not this member's) is played, one
//                       playout per sending slot. No relay policy: the forwarder's address is all it sees.
//   {"op":"mute","on":bool}  {"op":"stop"}
#ifdef OSYR_RTC_TEST_HOOKS
//   {"op":"test_block","ms":M}  test builds only: drop this member's media in and out for M ms (a broken path)
#endif
// Out (stdout): {"ev":"hello"}, {"ev":"signal","id":P,"m":M}, {"ev":"state","id":P,"s":".."}, {"ev":"guard","ok":true},
//   {"ev":"stats",...} every second (sent = frames sealed once for all; per connection: frames sent, seen, opened,
//   dropped, "wrong" = frames on P's connection that opened as another member's, rtp_ext and ext_ids as in 1:1;
//   per slot: frames opened; sealed_body = sizes after the header, always [80,80]), {"ev":"error","why":..,"id":P}
//   and {"ev":"ended","why":..}.
// Media: Opus 24 kbit/s CBR without DTX (60-byte frames, padded to 64 inside the AEAD: 80 sealed bytes); a frame
// that would need a second unit is dropped (oversize), never sent bigger. No RTP header extension is ever offered
// or answered (no audio level in the clear). A frame is played only when it opens with the KID's key AND the KID
// names the member of that connection (mesh); everything else is dropped (silence, never noise).
// Guard (as the page's): the microphone's sound is replaced by silence until GUARD_SENT frames were sealed and one
// opened; a connection that has been up CONN_GUARD_MS since it connected (or since the send key changed) without
// frames both ways stops the call with no_frames.
#include "groupcall.hpp"

#include "framecrypt.hpp"
#include "io.hpp"
#include "playout.hpp"
#include "rtp.hpp"

#include <opus.h>
#include <openssl/crypto.h>
#include <openssl/rand.h>
#include <rtc/rtc.hpp>

#include <algorithm>
#include <atomic>
#include <cmath>
#include <map>
#include <thread>
#include <vector>

namespace osyr {
namespace {

constexpr int GUARD_SENT = 5;
constexpr double CONN_GUARD_MS = 8000;
constexpr double KEEP_OLD_MS = 2000;
constexpr double QUIET_MS = 2500;
constexpr int BLOCK = Playout::BLOCK;
constexpr size_t MAX_CONNS = 31;
constexpr size_t MAX_SDP = 65536;
constexpr size_t MAX_PENDING_ICE = 64;
constexpr size_t MAX_REMOTE_ICE = 256;
constexpr int GROUP_BITRATE = 24000;
constexpr uint32_t SFU_ID = 0x10000;     // the forwarder connection (never a slot: slots are 0..65535)
constexpr size_t MAX_POSITIONS = 31;
const char *FMTP = "minptime=10;useinbandfec=1;cbr=1;usedtx=0;maxaveragebitrate=24000";

struct Conn {
    uint32_t id = 0;
    std::string role;
    std::shared_ptr<rtc::PeerConnection> pc;
    std::shared_ptr<rtc::Track> track;
    std::mutex m;  // pc, track, remote_set, pending, remote_ice
    bool remote_set = false;
    std::vector<rtc::Candidate> pending;
    size_t remote_ice = 0;
    int opus_pt = 111;
    uint32_t ssrc = 0;
    Playout playout;
    std::atomic<bool> connected{false};
    std::atomic<double> connected_at{0};
    std::atomic<double> last_rx{0};          // the last packet on this connection (plan 5.8)
    std::atomic<bool> quiet{false};
    std::atomic<uint64_t> sent{0}, seen{0}, opened{0}, dropped{0}, wrong{0}, rtp_ext{0};
    std::atomic<uint64_t> ext_seen[4] = {{0}, {0}, {0}, {0}};
    std::string state = "new";
    std::mutex state_m;
    // G6, the forwarder connection only: its recvonly tracks and one playout per sending slot
    bool sfu = false;
    std::vector<std::shared_ptr<rtc::Track>> positions;
    std::mutex pm;
    std::map<uint32_t, std::unique_ptr<Playout>> by_slot;

    json ext_ids() const {
        json v = json::array();
        for (unsigned i = 1; i < 256; i++)
            if (ext_seen[i / 64].load() & ((uint64_t)1 << (i % 64))) v.push_back(i);
        return v;
    }
    std::shared_ptr<rtc::Track> open_track() {
        std::lock_guard<std::mutex> l(m);
        return track && track->isOpen() ? track : nullptr;
    }
};

class GroupCall : public GroupHandler {
public:
    explicit GroupCall(const AudioOptions &a) : audio_(a) {}
    ~GroupCall() override { finish(); }

    bool running() const override { return running_; }
    int exit_code() const override { return exit_code_; }
    std::string end_why() override { std::lock_guard<std::mutex> l(end_m_); return end_why_; }

    void stop(const std::string &why, int code) override {
        std::lock_guard<std::mutex> l(end_m_);
        if (!running_) return;
        end_why_ = why;
        exit_code_ = code;
        running_ = false;
    }
    void error(const std::string &why, const std::string &detail = "") override {
        json e = {{"ev", "error"}, {"why", why}};
        if (!detail.empty()) e["detail"] = detail;
        emit(e);
        stop(why, 1);
    }

    void on_line(json &j) override {
        std::string op = j.value("op", "");
        if (op == "group") {
            if (sealer_) return error("bad_input", "group twice");
            if (!j.contains("slot") || !j["slot"].is_number_unsigned() || j["slot"].get<uint64_t>() > 0xffff)
                return error("bad_input", "slot");
            slot_ = j["slot"].get<uint32_t>();
            sealer_ = std::make_unique<GroupSealer>(slot_);
            return;
        }
        if (!sealer_) return error("bad_input", "group first");
        if (op == "sender_key") sender_key(j);
        else if (op == "hold") {
            uint32_t above = j.contains("above") ? id_of(j, "above") : 0;
            if (above > 0xffff) return error("bad_input", "above");
            std::lock_guard<std::mutex> l(crypt_m_);
            held_ = true;
            hold_above_ = std::max(hold_above_, above);
        } else if (op == "stats") emit_stats();
        else if (op == "forget") {
            uint32_t s = id_of(j, "slot");
            if (s > 0xffff) return error("bad_input", "slot");
            std::lock_guard<std::mutex> l(crypt_m_);
            opener_.forget(s);
        } else if (op == "peer") start_peer(j);
        else if (op == "sfu") start_sfu(j);
        else if (op == "signal") on_signal(j);
        else if (op == "close") close_peer(id_of(j, "id"));
        else if (op == "mute") muted_ = j.value("on", true);
#ifdef OSYR_RTC_TEST_HOOKS
        else if (op == "test_block") block_until_ = now_ms() + j.value("ms", 1e12);
#endif
        else if (op == "stop") stop("stopped", exit_code_);
        else error("bad_input", "op");
    }

    void tick() override {
        double now = now_ms();
        bool keyed;
        { std::lock_guard<std::mutex> l(crypt_m_); keyed = sealer_ && sealer_->has_key(); }
        for (auto &c : snapshot()) {
            // plan 5.8: voice is CBR both ways, so a connection that carried packets and then none for QUIET_MS
            // says "disconnected" (libjuice says "failed" only after 30 s); "connected" again when they come back.
            // OSYR's Python decides (on the forwarder, alone in the group, silence is normal).
            if (c->connected && c->last_rx > 0 && now - c->last_rx > QUIET_MS && !c->quiet.exchange(true))
                emit({{"ev", "state"}, {"id", c->id}, {"s", "disconnected"}});
            if (keyed && c->connected) {
                double since = std::max(c->connected_at.load(), active_since_.load());
                if (now - since > CONN_GUARD_MS && !(c->sent > 0 && c->seen > 0)) {
                    json e = {{"ev", "error"}, {"why", "no_frames"}, {"id", c->id}};
                    emit(e);
                    stop("no_frames", 1);
                    return;
                }
            }
        }
        if (now - last_stats_ >= 1000 && !conns_empty()) {
            last_stats_ = now;
            emit_stats();
        }
    }

    void finish() override {
        running_ = false;
        if (mic_.joinable()) mic_.join();
        if (speaker_.joinable()) speaker_.join();
        std::map<uint32_t, std::shared_ptr<Conn>> all;
        { std::lock_guard<std::mutex> l(conns_m_); all.swap(conns_); }
        for (auto &kv : all) shut(kv.second);
        std::lock_guard<std::mutex> l(crypt_m_);
        sealer_.reset();
        opener_.forget_all();
    }

private:
    // ---------- keys ----------
    static uint32_t id_of(const json &j, const char *k) {
        if (!j.contains(k) || !j[k].is_number_unsigned()) return UINT32_MAX;
        uint64_t v = j[k].get<uint64_t>();
        if (v == SFU_ID && std::string(k) == "id") return SFU_ID;   // the forwarder connection (G6)
        return v > 0xffff ? UINT32_MAX : (uint32_t)v;
    }

    void sender_key(json &j) {
        uint32_t s = id_of(j, "slot"), e = id_of(j, "epoch");
        Bytes key, salt;
        bool ok = s <= 0xffff && e <= 0xffff && j.contains("key") && j["key"].is_string() && j.contains("salt") &&
                  j["salt"].is_string() && unhex(j["key"].get_ref<const std::string &>(), 32, key) &&
                  unhex(j["salt"].get_ref<const std::string &>(), 12, salt);
        for (auto f : {"key", "salt"})   // the JSON text held the key too
            if (j.contains(f) && j[f].is_string()) { auto &t = j[f].get_ref<std::string &>(); OPENSSL_cleanse(t.data(), t.size()); }
        if (!ok) { wipe(key); wipe(salt); return error("bad_input", "sender_key"); }
        double now = now_ms();
        {
            std::lock_guard<std::mutex> l(crypt_m_);
            if (s == slot_) {
                if (held_ && e <= hold_above_) {
                    // a key of an epoch that still had the leaver: never seals (review G5.5)
                } else if (!(sealer_->has_key() && e <= sealer_->epoch())) {   // (never back to an older epoch)
                    sealer_->set_key(e, key, salt);
                    held_ = false;
                    active_since_ = now;
                    opener_.retire(e, now + KEEP_OLD_MS);
                }
            } else if (!opener_.add_key(s, e, key, salt)) {
                wipe(key); wipe(salt);
                error("bad_input", "too many keys");
                return;
            }
        }
        wipe(key);
        wipe(salt);
    }

    // ---------- media ----------
    void on_rtp(const std::shared_ptr<Conn> &c, const rtc::binary &pkt) {
        auto *b = reinterpret_cast<const uint8_t *>(pkt.data());
        RtpInfo r;
        if (now_ms() < block_until_) return;   // (test builds: a broken path)
        if (!rtp_payload(b, pkt.size(), c->opus_pt, r)) return;
        c->seen++;
        c->last_rx = now_ms();
        if (c->quiet.exchange(false)) emit({{"ev", "state"}, {"id", c->id}, {"s", "connected"}});
        if (b[0] & 0x10) {
            c->rtp_ext++;
            rtp_ext_ids(b, pkt.size(), [&c](unsigned id) { if (id < 256) c->ext_seen[id / 64] |= (uint64_t)1 << (id % 64); });
        }
        Bytes frame;
        uint32_t from = UINT32_MAX;
        bool ok;
        {
            std::lock_guard<std::mutex> l(crypt_m_);
            ok = opener_.open(b + r.off, r.end - r.off, now_ms(), frame, from);
            if (ok && c->sfu) ok = from != slot_;          // forwarder: any roster member but this one
            if (ok && (from == c->id || c->sfu)) slot_opened_[from]++;
        }
        if (ok && c->sfu) {
            opened_++;
            c->opened++;
            std::lock_guard<std::mutex> l(c->pm);
            auto &pl = c->by_slot[from];
            if (!pl) pl = std::make_unique<Playout>();
            pl->push(r.seq, r.ts, std::move(frame), now_ms());
        } else if (ok && from == c->id) {
            opened_++;
            c->opened++;
            c->playout.push(r.seq, r.ts, std::move(frame), now_ms());
        } else {
            if (ok) c->wrong++;   // authentic, but not the frame of this connection's member: not played
            dropped_++;
            c->dropped++;
        }
        check_guard();
    }

    void check_guard() {
        // one frame must OPEN (not only arrive): frames that all drop are no proof the voice is sealed end to end
        if (!guard_ok_ && sent_ >= GUARD_SENT && opened_ >= 1 && !guard_ok_.exchange(true))
            emit({{"ev", "guard"}, {"ok", true}});
    }

    void mic_loop() {
        std::unique_ptr<AudioIn> in;
        try { in = open_audio_in(audio_); } catch (const std::exception &e) { return error("audio", e.what()); }
        int err = 0;
        OpusEncoder *enc = opus_encoder_create(48000, 1, OPUS_APPLICATION_VOIP, &err);
        if (err != OPUS_OK) return error("internal", "opus encoder");
        opus_encoder_ctl(enc, OPUS_SET_BITRATE(GROUP_BITRATE));
        opus_encoder_ctl(enc, OPUS_SET_INBAND_FEC(1));
        opus_encoder_ctl(enc, OPUS_SET_PACKET_LOSS_PERC(10));
        opus_encoder_ctl(enc, OPUS_SET_COMPLEXITY(5));
        opus_encoder_ctl(enc, OPUS_SET_VBR(0));  // constant bitrate, no DTX: every frame one size
        opus_encoder_ctl(enc, OPUS_SET_DTX(0));
        int16_t pcm[BLOCK], zero[BLOCK] = {0};
        uint8_t opus[1500];
        uint32_t ts;
        if (RAND_bytes(reinterpret_cast<unsigned char *>(&ts), sizeof ts) != 1) { opus_encoder_destroy(enc); return error("internal", "random"); }
        Bytes sealed;
        std::vector<std::pair<std::shared_ptr<Conn>, std::shared_ptr<rtc::Track>>> out;
        while (running_) {
            if (!in->read(pcm, BLOCK)) { error("audio", "microphone read"); break; }
            ts += BLOCK;
            out.clear();
            for (auto &c : snapshot()) if (auto t = c->open_track()) out.emplace_back(c, t);
            if (out.empty()) continue;
            const int16_t *src = (guard_ok_ && !muted_) ? pcm : zero;
            int n = opus_encode(enc, src, BLOCK, opus, sizeof opus);
            if (n < 0) continue;
            if ((size_t)n + 2 > GROUP_PAD) { oversize_++; continue; }   // never sent bigger (review G4.10)
            bool ok;
            {
                std::lock_guard<std::mutex> l(crypt_m_);
                if (!sealer_ || !sealer_->has_key()) continue;          // no key yet: nothing leaves
                if (held_) { held_n_++; continue; }                     // a member left: not with the old key
                ok = sealer_->seal(opus, (size_t)n, sealed);
            }
            if (!ok) { seal_fail_++; continue; }
            sent_++;
            uint64_t kid, ctr;
            size_t hl;
            if (parse_frame_header(sealed.data(), sealed.size(), kid, ctr, hl)) {
                uint64_t body = sealed.size() - hl;
                if (body < body_min_) body_min_ = body;
                if (body > body_max_) body_max_ = body;
            }
            if (now_ms() < block_until_) continue;   // (test builds: a broken path)
            for (auto &ct : out) {
                try {
                    ct.second->sendFrame(reinterpret_cast<const rtc::byte *>(sealed.data()), sealed.size(), rtc::FrameInfo(ts));
                    ct.first->sent++;
                } catch (const std::exception &) { /* closing */ }
            }
            check_guard();
        }
        opus_encoder_destroy(enc);
    }

    // The mixer: one block from every connection's playout, summed, a soft knee above 3/4 of full scale.
    static int16_t soft(int32_t s) {
        double x = s / 32768.0, a = std::fabs(x);
        if (a > 0.75) a = 0.75 + 0.25 * std::tanh((a - 0.75) / 0.25);
        return (int16_t)std::lround((x < 0 ? -a : a) * 32767.0);
    }

    void speaker_loop() {
        std::unique_ptr<AudioOut> o;
        try { o = open_audio_out(audio_); } catch (const std::exception &e) { return error("audio", e.what()); }
        int16_t pcm[BLOCK], one[BLOCK];
        int32_t mix[BLOCK];
        while (running_) {
            std::fill(mix, mix + BLOCK, 0);
            for (auto &c : snapshot()) {
                if (c->sfu) {   // G6: one playout per sending slot on the forwarder connection
                    std::lock_guard<std::mutex> l(c->pm);
                    for (auto &kv : c->by_slot) {
                        kv.second->pull(one);
                        for (int i = 0; i < BLOCK; i++) mix[i] += one[i];
                    }
                    continue;
                }
                c->playout.pull(one);
                for (int i = 0; i < BLOCK; i++) mix[i] += one[i];
            }
            for (int i = 0; i < BLOCK; i++) pcm[i] = soft(mix[i]);
            if (!o->write(pcm, BLOCK)) { error("audio", "loudspeaker write"); break; }
        }
    }

    // ---------- connections ----------
    std::vector<std::shared_ptr<Conn>> snapshot() {
        std::lock_guard<std::mutex> l(conns_m_);
        std::vector<std::shared_ptr<Conn>> v;
        for (auto &kv : conns_) v.push_back(kv.second);
        return v;
    }
    bool conns_empty() { std::lock_guard<std::mutex> l(conns_m_); return conns_.empty(); }
    std::shared_ptr<Conn> find(uint32_t id) {
        std::lock_guard<std::mutex> l(conns_m_);
        auto it = conns_.find(id);
        return it == conns_.end() ? nullptr : it->second;
    }

    rtc::Description::Audio audio_desc(const std::shared_ptr<Conn> &c, const std::string &mid) {
        rtc::Description::Audio a(mid, rtc::Description::Direction::SendRecv);
        a.addOpusCodec(c->opus_pt, std::string(FMTP));
        a.addSSRC(c->ssrc, std::string("osyr-call"), std::string("osyr"), std::string("osyr-voice"));
        return a;   // (no extmap: no RTP header extension is ever offered or answered)
    }

    void setup_track(const std::shared_ptr<Conn> &c, std::shared_ptr<rtc::Track> t) {
        auto cfg = std::make_shared<rtc::RtpPacketizationConfig>(c->ssrc, "osyr-call", (uint8_t)c->opus_pt,
                                                                 rtc::OpusRtpPacketizer::DefaultClockRate);
        auto pack = std::make_shared<rtc::OpusRtpPacketizer>(cfg);
        pack->addToChain(std::make_shared<rtc::RtcpSrReporter>(cfg));
        pack->addToChain(std::make_shared<rtc::RtcpReceivingSession>());
        t->setMediaHandler(pack);
        std::weak_ptr<Conn> w = c;
        t->onMessage([this, w](rtc::binary b) {
            auto c2 = w.lock();
            if (!running_ || !c2) return;
            try { on_rtp(c2, b); } catch (const std::exception &) { dropped_++; }
        }, nullptr);
        c->track = t;   // (c->m held by the caller)
    }

    void start_peer(const json &j) {
        uint32_t id = id_of(j, "id");
        std::string role = j.value("role", "");
        if (id > 0xffff || id == slot_) return error("bad_input", "peer id");
        if (sfu_used_ || find(SFU_ID)) return error("bad_input", "peer after the forwarder");   // never back to the mesh
        if (role != "offer" && role != "answer") return error("bad_input", "role");
        if (find(id)) return error("bad_input", "peer twice");
        { std::lock_guard<std::mutex> l(conns_m_); if (conns_.size() >= MAX_CONNS) return error("bad_input", "too many peers"); }
        rtc::Configuration cfg;
        if (j.contains("ice")) {
            if (!j["ice"].is_array() || j["ice"].size() > 8) return error("bad_input", "ice");
            for (auto &u : j["ice"]) {
                if (!u.is_string()) return error("bad_input", "ice");
                try { cfg.iceServers.emplace_back(u.get<std::string>()); } catch (const std::exception &) { return error("bad_input", "ice server"); }
            }
        }
        if (j.value("relay", true)) cfg.iceTransportPolicy = rtc::TransportPolicy::Relay;
        auto c = std::make_shared<Conn>();
        c->id = id;
        c->role = role;
        if (RAND_bytes(reinterpret_cast<unsigned char *>(&c->ssrc), sizeof c->ssrc) != 1) return error("internal", "random");
        auto pc = std::make_shared<rtc::PeerConnection>(cfg);
        std::weak_ptr<Conn> w = c;
        pc->onLocalDescription([id](rtc::Description d) {
            emit({{"ev", "signal"}, {"id", id}, {"m", {{"t", "sdp"}, {"d", {{"type", d.typeString()}, {"sdp", std::string(d)}}}}}});
        });
        pc->onLocalCandidate([id](rtc::Candidate cand) {
            emit({{"ev", "signal"}, {"id", id}, {"m", {{"t", "ice"}, {"c", {{"candidate", cand.candidate()}, {"sdpMid", cand.mid()}, {"sdpMLineIndex", 0}}}}}});
        });
        pc->onStateChange([this, w, id](rtc::PeerConnection::State s) {
            const char *name = "connecting";
            switch (s) {
            case rtc::PeerConnection::State::New: name = "new"; break;
            case rtc::PeerConnection::State::Connecting: name = "connecting"; break;
            case rtc::PeerConnection::State::Connected: name = "connected"; break;
            case rtc::PeerConnection::State::Disconnected: name = "disconnected"; break;
            case rtc::PeerConnection::State::Failed: name = "failed"; break;
            case rtc::PeerConnection::State::Closed: name = "closed"; break;
            }
            if (auto c2 = w.lock()) {
                { std::lock_guard<std::mutex> l(c2->state_m); c2->state = name; }
                if (s == rtc::PeerConnection::State::Connected && !c2->connected) {
                    c2->connected_at = now_ms();
                    c2->connected = true;
                }
            }
            emit({{"ev", "state"}, {"id", id}, {"s", name}});   // (a failed path ends that connection, not the call)
        });
        {
            std::lock_guard<std::mutex> l(c->m);
            c->pc = pc;
            if (role == "offer") {
                setup_track(c, pc->addTrack(audio_desc(c, "0")));
                pc->setLocalDescription(rtc::Description::Type::Offer);
            }
        }
        { std::lock_guard<std::mutex> l(conns_m_); conns_[id] = c; }
        if (!threads_) {
            threads_ = true;
            mic_ = std::thread(&GroupCall::mic_loop, this);
            speaker_ = std::thread(&GroupCall::speaker_loop, this);
        }
    }

    // G6: one connection to the forwarder (plan 7.6). Offerer: one sendonly + N recvonly audio m-lines, no extmap.
    void start_sfu(const json &j) {
        if (find(SFU_ID)) return error("bad_input", "forwarder twice");   // (a rejoin closes the old one first)
        uint32_t n = id_of(j, "positions");
        if (n < 1 || n > MAX_POSITIONS) return error("bad_input", "positions");
        rtc::Configuration cfg;
        if (j.contains("ice")) {
            if (!j["ice"].is_array() || j["ice"].size() > 8) return error("bad_input", "ice");
            for (auto &u : j["ice"]) {
                if (!u.is_string()) return error("bad_input", "ice");
                try { cfg.iceServers.emplace_back(u.get<std::string>()); } catch (const std::exception &) { return error("bad_input", "ice server"); }
            }
        }
        sfu_used_ = true;
        // the mesh connections go: from now on the forwarder carries every voice
        std::map<uint32_t, std::shared_ptr<Conn>> old;
        { std::lock_guard<std::mutex> l(conns_m_); old.swap(conns_); }
        for (auto &kv : old) shut(kv.second);
        auto c = std::make_shared<Conn>();
        c->id = SFU_ID;
        c->role = "offer";
        c->sfu = true;
        if (RAND_bytes(reinterpret_cast<unsigned char *>(&c->ssrc), sizeof c->ssrc) != 1) return error("internal", "random");
        auto pc = std::make_shared<rtc::PeerConnection>(cfg);
        std::weak_ptr<Conn> w = c;
        uint32_t id = SFU_ID;
        pc->onLocalDescription([id](rtc::Description d) {
            emit({{"ev", "signal"}, {"id", id}, {"m", {{"t", "sdp"}, {"d", {{"type", d.typeString()}, {"sdp", std::string(d)}}}}}});
        });
        pc->onStateChange([w, id](rtc::PeerConnection::State s) {
            const char *name = "connecting";
            switch (s) {
            case rtc::PeerConnection::State::New: name = "new"; break;
            case rtc::PeerConnection::State::Connecting: name = "connecting"; break;
            case rtc::PeerConnection::State::Connected: name = "connected"; break;
            case rtc::PeerConnection::State::Disconnected: name = "disconnected"; break;
            case rtc::PeerConnection::State::Failed: name = "failed"; break;
            case rtc::PeerConnection::State::Closed: name = "closed"; break;
            }
            if (auto c2 = w.lock()) {
                { std::lock_guard<std::mutex> l(c2->state_m); c2->state = name; }
                if (s == rtc::PeerConnection::State::Connected && !c2->connected) {
                    c2->connected_at = now_ms();
                    c2->connected = true;
                }
            }
            emit({{"ev", "state"}, {"id", id}, {"s", name}});
        });
        {
            std::lock_guard<std::mutex> l(c->m);
            c->pc = pc;
            rtc::Description::Audio send("0", rtc::Description::Direction::SendOnly);
            send.addOpusCodec(c->opus_pt, std::string(FMTP));
            send.addSSRC(c->ssrc, std::string("osyr-call"), std::string("osyr"), std::string("osyr-voice"));
            setup_track(c, pc->addTrack(send));
            for (uint32_t i = 1; i <= n; i++) {
                rtc::Description::Audio recv(std::to_string(i), rtc::Description::Direction::RecvOnly);
                recv.addOpusCodec(c->opus_pt, std::string(FMTP));
                auto t = pc->addTrack(recv);
                t->setMediaHandler(std::make_shared<rtc::RtcpReceivingSession>());
                t->onMessage([this, w](rtc::binary b) {
                    auto c2 = w.lock();
                    if (!running_ || !c2) return;
                    try { on_rtp(c2, b); } catch (const std::exception &) { dropped_++; }
                }, nullptr);
                c->positions.push_back(t);
            }
            pc->setLocalDescription(rtc::Description::Type::Offer);
        }
        { std::lock_guard<std::mutex> l(conns_m_); conns_[SFU_ID] = c; }
        if (!threads_) {
            threads_ = true;
            mic_ = std::thread(&GroupCall::mic_loop, this);
            speaker_ = std::thread(&GroupCall::speaker_loop, this);
        }
    }

    void on_signal(const json &j) {
        auto c = find(id_of(j, "id"));
        if (!c) return;   // (that member left meanwhile)
        const json &m = j.at("m");
        std::string t = m.value("t", "");
        std::lock_guard<std::mutex> l(c->m);
        if (t == "sdp") {
            const json &d = m.at("d");
            const std::string &type = d.at("type").get_ref<const std::string &>(), &sdp = d.at("sdp").get_ref<const std::string &>();
            if (sdp.size() > MAX_SDP) return error("bad_input", "sdp too long");
            if (c->remote_set) return error("bad_input", "unexpected sdp");   // one offer, one answer: never a renegotiation
            if (c->role == "answer" && type == "offer") {
                rtc::Description remote(sdp, type);
                std::string mid;
                int pt = -1;
                for (int i = 0; i < remote.mediaCount() && pt < 0; i++) {
                    auto v = remote.media(i);
                    if (!std::holds_alternative<rtc::Description::Media *>(v)) continue;
                    auto *media = std::get<rtc::Description::Media *>(v);
                    if (media->type() != "audio") continue;
                    for (int p : media->payloadTypes()) {
                        auto *map = media->rtpMap(p);
                        std::string f = map->format;
                        for (auto &ch : f) ch = (char)tolower(ch);
                        if (f == "opus" && map->clockRate == 48000) { pt = p; mid = media->mid(); break; }
                    }
                }
                if (pt < 0) return error("bad_input", "the offer has no Opus audio");
                c->opus_pt = pt;
                setup_track(c, c->pc->addTrack(audio_desc(c, mid)));
                c->pc->setRemoteDescription(remote);
            } else if (c->sfu && type == "answer") {
                c->pc->setRemoteDescription(rtc::Description(sdp, type));   // (the forwarder's candidates are in it)
            } else if (c->role == "offer" && type == "answer") {
                c->pc->setRemoteDescription(rtc::Description(sdp, type));
            } else return error("bad_input", "unexpected sdp");
            c->remote_set = true;
            for (auto &cand : c->pending) add_candidate(c, cand);
            c->pending.clear();
        } else if (t == "ice") {
            const json &cj = m.at("c");
            std::string cand = cj.value("candidate", ""), mid = cj.value("sdpMid", "0");
            if (cand.empty() || cand.size() > 1024 || mid.size() > 64) return;
            try {
                rtc::Candidate rc(cand, mid);
                if (c->remote_set) add_candidate(c, rc);
                else if (c->pending.size() < MAX_PENDING_ICE) c->pending.push_back(rc);
            } catch (const std::exception &) { /* unusable: skipped */ }
        } else return error("bad_input", "signal type");
    }

    void add_candidate(const std::shared_ptr<Conn> &c, const rtc::Candidate &cand) {
        if (c->remote_ice >= MAX_REMOTE_ICE) return;
        c->remote_ice++;
        try { c->pc->addRemoteCandidate(cand); } catch (const std::exception &) {}
    }

    void shut(const std::shared_ptr<Conn> &c) {
        std::shared_ptr<rtc::PeerConnection> p;
        {
            std::lock_guard<std::mutex> l(c->m);
            c->track.reset();
            c->positions.clear();
            p = c->pc;
            c->pc.reset();
        }
        if (p) { p->onStateChange(nullptr); p->close(); }
    }

    void close_peer(uint32_t id) {
        std::shared_ptr<Conn> c;
        {
            std::lock_guard<std::mutex> l(conns_m_);
            auto it = conns_.find(id);
            if (it == conns_.end()) return;
            c = it->second;
            conns_.erase(it);
        }
        shut(c);
    }

    void emit_stats() {
        GroupDrops d;
        json slots = json::object();
        uint32_t epoch = 0;
        bool keyed = false, holding = false;
        {
            std::lock_guard<std::mutex> l(crypt_m_);
            holding = held_;
            d = opener_.dropped;
            for (auto &kv : slot_opened_) slots[std::to_string(kv.first)] = kv.second;
            if (sealer_ && sealer_->has_key()) { keyed = true; epoch = sealer_->epoch(); }
        }
        json conns = json::object();
        PlayoutStats tot;
        for (auto &c : snapshot()) {
            std::string st;
            { std::lock_guard<std::mutex> l(c->state_m); st = c->state; }
            PlayoutStats p = c->playout.stats();
            if (c->sfu) {   // G6: the forwarder's playouts, one per sending slot
                std::lock_guard<std::mutex> l(c->pm);
                for (auto &kv : c->by_slot) {
                    PlayoutStats q = kv.second->stats();
                    p.played += q.played; p.plc += q.plc; p.fec += q.fec; p.underruns += q.underruns; p.late += q.late;
                }
            }
            tot.played += p.played; tot.plc += p.plc; tot.fec += p.fec; tot.underruns += p.underruns; tot.late += p.late;
            conns[std::to_string(c->id)] = {{"s", st}, {"sent", (uint64_t)c->sent}, {"seen", (uint64_t)c->seen},
                                            {"opened", (uint64_t)c->opened}, {"dropped", (uint64_t)c->dropped},
                                            {"wrong", (uint64_t)c->wrong}, {"rtp_ext", (uint64_t)c->rtp_ext},
                                            {"ext_ids", c->ext_ids()}, {"played", p.played}};
        }
        emit({{"ev", "stats"}, {"sent", (uint64_t)sent_}, {"opened", (uint64_t)opened_}, {"dropped", (uint64_t)dropped_},
              {"drops", {{"bad", d.bad}, {"replay", d.replay}, {"old", d.old}, {"nokey", d.nokey}}},
              {"oversize", (uint64_t)oversize_}, {"held", (uint64_t)held_n_}, {"holding", holding}, {"seal_fail", (uint64_t)seal_fail_},
              {"sealed_body", {sent_ ? (uint64_t)body_min_ : 0, (uint64_t)body_max_}}, {"slots", slots},
              {"epoch", keyed ? json(epoch) : json(nullptr)}, {"conns", conns},
              {"playout", {{"played", tot.played}, {"fec", tot.fec}, {"plc", tot.plc}, {"late", tot.late}, {"underruns", tot.underruns}}},
              {"guard", (bool)guard_ok_}, {"muted", (bool)muted_}});
    }

    AudioOptions audio_;
    std::atomic<bool> running_{true};
    std::atomic<int> exit_code_{0};
    std::string end_why_ = "stopped";
    std::mutex end_m_;

    uint32_t slot_ = 0;
    std::mutex crypt_m_;                 // sealer_, opener_, held_, slot_opened_
    std::unique_ptr<GroupSealer> sealer_;
    GroupOpener opener_;
    bool held_ = false;
    uint32_t hold_above_ = 0;
    std::map<uint32_t, uint64_t> slot_opened_;

    std::mutex conns_m_;
    std::map<uint32_t, std::shared_ptr<Conn>> conns_;
    bool threads_ = false;
    bool sfu_used_ = false;              // once on the forwarder, never a mesh connection again (also after a rejoin)
    std::thread mic_, speaker_;

    std::atomic<bool> guard_ok_{false}, muted_{false};
    std::atomic<double> active_since_{0};
    std::atomic<double> block_until_{0};     // test builds only (test_block)
    double last_stats_ = 0;
    std::atomic<uint64_t> sent_{0}, opened_{0}, dropped_{0}, oversize_{0}, held_n_{0}, seal_fail_{0};
    std::atomic<uint64_t> body_min_{UINT64_MAX}, body_max_{0};
};

}  // namespace

std::unique_ptr<GroupHandler> make_group_call(const AudioOptions &audio) { return std::make_unique<GroupCall>(audio); }

}  // namespace osyr
