// osyr-call-rtc, group mode (docs/GROUP-CALLS-PLAN.md 5.2-5.3, 8; piece G5): a mesh of up to MAX_CONNS WebRTC
// connections, ONE Opus encoder (24 kbit/s CBR) and ONE GroupSealer whose sealed frame goes to every connection,
// one playout buffer per connection and a mixer to the loudspeaker. The protocol is at the top of groupcall.cpp.
#pragma once

#include "audio.hpp"

#include <nlohmann/json.hpp>

#include <memory>
#include <string>

namespace osyr {

class GroupHandler {
public:
    virtual ~GroupHandler() = default;
    virtual void on_line(nlohmann::json &j) = 0;  // one op (the first one was {"op":"group",...})
    virtual void tick() = 0;                       // every ~100 ms
    virtual void finish() = 0;                     // threads joined, connections closed, keys wiped
    virtual bool running() const = 0;
    virtual int exit_code() const = 0;
    virtual std::string end_why() = 0;
    virtual void stop(const std::string &why, int code) = 0;
    virtual void error(const std::string &why, const std::string &detail = "") = 0;
};

std::unique_ptr<GroupHandler> make_group_call(const AudioOptions &audio);

}  // namespace osyr
