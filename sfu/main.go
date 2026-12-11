// osyr-sfu: the forwarder (SFU) of OSYR private group calls, docs/GROUP-CALLS-PLAN.md 4.2 and 7.6 (piece G6).
//
// It forwards each member's SEALED voice frames to the other members of the group. It never holds a key and never
// opens a frame (they are sealed end to end with sender keys only the members hold, plan 5.3); it does not decode,
// mix, pick speakers or record. It sees which connections belong to a group, their addresses and packet sizes and
// times, nothing else. Everything lives in RAM; the log has counters only (no group id, slot or address).
//
// Signalling: one URL, POST /v1 (or /sfu/v1, /call/sfu/v1) with a JSON object:
//
//	{"op":"join","ticket":T,"sdp":OFFER} -> {"r":"ok","sdp":ANSWER} | {"r":"gone"} | 400 | 429 {"r":"limit"}
//	{"op":"kick","ticket":K}             -> {"r":"ok"} | {"r":"gone"}
//	{"op":"renew","tickets":[R...]}      -> {"r":"ok","n":renewed tickets}
//
// T is a short-lived join ticket the call server gives an admitted member (op group.sfu); K is a kick ticket the
// call server sends when a member leaves or is removed, or the group ends (internal/ticket for the format); a join
// ticket joins once. R: the call server renews every present member's leg every two minutes; a leg not renewed for
// --lease goes, so a kick lost while either server restarted cannot leave a removed member connected. The
// offer: one sendonly audio m-line and 1..max-1 recvonly audio m-lines, nothing else; the answer carries every
// candidate of the forwarder (no trickle). Apache passes /sfu/v1 of call.ccmai.org to this port; the media go to
// the UDP port(s) below, directly from the members (the forwarder is on a public address, so no relay is needed,
// and members see only its address, never each other's: G-D4).
//
// Usage: osyr-sfu --secret-file F [--listen 127.0.0.1:8096] [--udp-ip 0.0.0.0] [--ports 49210-49260] [--mux=true]
//
//	[--public-ip IP] [--max-groups 64] [--max-members 25] [--max-peers 400] [--rate-kbps 96] ...
package main

import (
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/pion/dtls/v3"
	"github.com/pion/ice/v4"
	"github.com/pion/interceptor"
	"github.com/pion/logging"
	"github.com/pion/webrtc/v4"
	"osyr.org/sfu/internal/ticket"
)

type config struct {
	secret                  []byte
	maxGroups, maxMembers   int
	maxPeers, maxPayload    int
	minPayload              int
	rateBytes, burstBytes   int
	ratePkts, burstPkts     int
	connectTimeout, maxLife time.Duration
	gatherTimeout, lease    time.Duration
	capture                 string
}

// startProfiler is set only in a build with the "pprof" tag (pprof.go): the default binary has no profiler at all.
var startProfiler func(addr string)

func main() {
	var (
		secretFile = flag.String("secret-file", "", "the secret shared with the call server (at least 32 bytes), read once at start")
		listen     = flag.String("listen", "127.0.0.1:8096", "HTTP signalling address (behind Apache)")
		udpIP      = flag.String("udp-ip", "0.0.0.0", "address the media UDP port(s) bind to")
		ports      = flag.String("ports", "49210-49260", "UDP port range for media")
		mux        = flag.Bool("mux", true, "every port of --ports is bound at start and carries many connections (spread in turn); off: each connection binds its own port from the range (at most one connection per port)")
		publicIP   = flag.String("public-ip", "", "the address members reach (written in the answer's candidates); empty: the bound address")
		loopback   = flag.Bool("loopback", false, "tests: offer loopback candidates")
		maxGroups  = flag.Int("max-groups", 64, "groups at once")
		maxMembers = flag.Int("max-members", 25, "members per group (the call server's --group-max must not be above it)")
		maxPeers   = flag.Int("max-peers", 400, "connections at once, all groups")
		minPayload = flag.Int("min-payload", 84, "smallest RTP payload forwarded (a sealed voice frame is 84-91 bytes)")
		maxPayload = flag.Int("max-payload", 91, "largest RTP payload forwarded")
		rateKbps   = flag.Int("rate-kbps", 96, "most a member may send, kbit/s on the wire (one voice stream is ~60)")
		ratePps    = flag.Int("rate-pps", 60, "most packets a member may send per second (voice is 50)")
		lease      = flag.Duration("lease", 5*time.Minute, "a leg the call server has not renewed for this long goes (it renews every 2 min)")
		lifeH      = flag.Float64("max-life-hours", 4, "a connection is closed after this (the longest call)")
		statsEvery = flag.Duration("stats-every", 10*time.Minute, "how often counters go to the log")
		capture    = flag.String("capture", "", "TESTS ONLY: write sizes and header flags of every packet received to this file")
	)
	profile := new(string)
	if startProfiler != nil {
		flag.StringVar(profile, "pprof", "", "TESTS ONLY: serve Go's profiler on this loopback address")
	}
	flag.Parse()
	log.SetFlags(0)
	if *secretFile == "" {
		log.Fatal("--secret-file is required")
	}
	raw, err := os.ReadFile(*secretFile)
	if err != nil {
		log.Fatal("cannot read the secret file")
	}
	secret := bytes.TrimSpace(raw)
	if len(secret) < 32 {
		log.Fatal("the secret must be at least 32 bytes")
	}
	lo, hi, err := portRange(*ports)
	if err != nil {
		log.Fatal(err)
	}
	if *maxMembers < 2 || *maxMembers > 32 {
		log.Fatal("--max-members must be 2..32")
	}
	if *minPayload < 1 || *minPayload > *maxPayload || *ratePps < 1 || *lease < 10*time.Second {
		log.Fatal("--min-payload must be 1..--max-payload, --rate-pps at least 1, --lease at least 10s")
	}
	cfg := config{secret: secret, maxGroups: *maxGroups, maxMembers: *maxMembers, maxPeers: *maxPeers, maxPayload: *maxPayload,
		minPayload: *minPayload, rateBytes: *rateKbps * 1000 / 8, burstBytes: *rateKbps * 1000 / 8,
		ratePkts: *ratePps, burstPkts: *ratePps, connectTimeout: 30 * time.Second,
		maxLife: time.Duration(*lifeH * float64(time.Hour)), gatherTimeout: 5 * time.Second, lease: *lease, capture: *capture}

	apis, err := buildAPIs(*udpIP, lo, hi, *mux, *publicIP, *loopback)
	if err != nil {
		log.Fatal(err)
	}
	s := newServer(cfg, apis)
	if *profile != "" {
		if err := loopbackOnly(*profile); err != nil {
			log.Fatal(err)
		}
		startProfiler(*profile)
	}
	ln, err := net.Listen("tcp", *listen)
	if err != nil {
		log.Fatal("cannot listen for signalling")
	}
	srv := &http.Server{Handler: s, ReadTimeout: 10 * time.Second, WriteTimeout: 15 * time.Second, MaxHeaderBytes: 8192,
		ErrorLog: log.New(io.Discard, "", 0)}
	go func() {
		t := time.NewTicker(*statsEvery)
		for range t.C {
			s.purgeBans()
			b, _ := json.Marshal(s.counts())
			log.Printf("stats %s", b)
		}
	}()
	go func() {
		t := time.NewTicker(max(time.Second, *lease/10))
		for range t.C {
			s.expireLeases()
		}
	}()
	go func() {
		c := make(chan os.Signal, 1)
		signal.Notify(c, syscall.SIGTERM, syscall.SIGINT)
		<-c
		b, _ := json.Marshal(s.counts())
		log.Printf("stats %s", b)
		os.Exit(0)
	}()
	mode := "one port per connection"
	if *mux {
		mode = fmt.Sprintf("%d muxed ports", len(apis))
	}
	log.Printf("osyr-sfu on %s, media UDP %d-%d (%s), RAM only", ln.Addr(), lo, hi, mode)
	if err := srv.Serve(ln); err != nil {
		log.Fatal("signalling stopped")
	}
}

// loopbackOnly: the profiler may listen on a loopback address only (127.0.0.0/8, ::1), never on a name or "any".
func loopbackOnly(addr string) error {
	h, _, err := net.SplitHostPort(addr)
	if ip := net.ParseIP(h); err != nil || ip == nil || !ip.IsLoopback() {
		return fmt.Errorf("--pprof must be a loopback address with a port, like 127.0.0.1:6060")
	}
	return nil
}

func portRange(s string) (int, int, error) {
	a, b, ok := strings.Cut(s, "-")
	lo, e1 := strconv.Atoi(a)
	hi, e2 := strconv.Atoi(b)
	if !ok || e1 != nil || e2 != nil || lo < 1024 || hi > 65535 || lo > hi {
		return 0, 0, fmt.Errorf("--ports must look like 49210-49260")
	}
	return lo, hi, nil
}

// buildAPIs: with mux, one API per port of the range, each with its own socket; else one API.
func buildAPIs(udpIP string, lo, hi int, mux bool, publicIP string, loopback bool) ([]*webrtc.API, error) {
	if !mux {
		a, err := buildAPI(udpIP, lo, hi, false, publicIP, loopback)
		return []*webrtc.API{a}, err
	}
	var out []*webrtc.API
	for p := lo; p <= hi; p++ {
		a, err := buildAPI(udpIP, p, p, true, publicIP, loopback)
		if err != nil {
			return nil, err
		}
		out = append(out, a)
	}
	return out, nil
}

// buildAPI: Opus only, NO header extension registered (none can be negotiated: no audio level), no interceptors
// (no NACK, no reports, no bandwidth estimation: nothing that reads the media), pion's own log off.
func buildAPI(udpIP string, lo, hi int, mux bool, publicIP string, loopback bool) (*webrtc.API, error) {
	me := &webrtc.MediaEngine{}
	if err := me.RegisterCodec(webrtc.RTPCodecParameters{
		RTPCodecCapability: webrtc.RTPCodecCapability{MimeType: webrtc.MimeTypeOpus, ClockRate: 48000, Channels: 2,
			SDPFmtpLine: "minptime=10;useinbandfec=1"},
		PayloadType: 111,
	}, webrtc.RTPCodecTypeAudio); err != nil {
		return nil, err
	}
	se := webrtc.SettingEngine{}
	se.LoggerFactory = &logging.DefaultLoggerFactory{Writer: io.Discard, DefaultLogLevel: logging.LogLevelDisabled,
		ScopeLevels: map[string]logging.LogLevel{}}
	// AES-GCM first: one pass with AES-NI, cheaper per packet than AES-CM + HMAC-SHA1 (measured, plan 7.6)
	se.SetSRTPProtectionProfiles(dtls.SRTP_AEAD_AES_128_GCM, dtls.SRTP_AES128_CM_HMAC_SHA1_80)
	se.SetLite(true) // the forwarder is on a public address: it only answers the members' checks
	se.SetICEMulticastDNSMode(ice.MulticastDNSModeDisabled)
	// IPv4 only for now: the provider's firewall rules for the media ports are IPv4 (plan 7.6; IPv6 can come later)
	se.SetNetworkTypes([]webrtc.NetworkType{webrtc.NetworkTypeUDP4})
	se.SetIncludeLoopbackCandidate(loopback)
	se.SetICETimeouts(10*time.Second, 25*time.Second, 2*time.Second)
	if publicIP != "" {
		if net.ParseIP(publicIP) == nil {
			return nil, fmt.Errorf("--public-ip is not an address")
		}
		se.SetNAT1To1IPs([]string{publicIP}, webrtc.ICECandidateTypeHost)
	}
	ip := net.ParseIP(udpIP)
	if ip == nil {
		return nil, fmt.Errorf("--udp-ip is not an address")
	}
	if mux {
		conn, err := net.ListenUDP("udp", &net.UDPAddr{IP: ip, Port: lo})
		if err != nil {
			return nil, fmt.Errorf("cannot bind UDP port %d", lo)
		}
		_ = conn.SetReadBuffer(4 << 20) // bursts of many members on one socket (the kernel caps it at rmem_max)
		_ = conn.SetWriteBuffer(4 << 20)
		se.SetICEUDPMux(webrtc.NewICEUDPMux(nil, conn))
	} else {
		if err := se.SetEphemeralUDPPortRange(uint16(lo), uint16(hi)); err != nil {
			return nil, err
		}
		se.SetIPFilter(func(a net.IP) bool { return ip.IsUnspecified() || a.Equal(ip) })
	}
	// an EMPTY interceptor registry: pion otherwise adds its defaults (transport-wide congestion control, which
	// negotiates a header extension, NACK, reports, stats)
	return webrtc.NewAPI(webrtc.WithMediaEngine(me), webrtc.WithSettingEngine(se), webrtc.WithInterceptorRegistry(&interceptor.Registry{})), nil
}

// ServeHTTP: one URL, POST, JSON; ids never in a URL; answers "gone" for every ticket problem.
func (s *Server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	answer := func(code int, v any) {
		b, _ := json.Marshal(v)
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")
		w.WriteHeader(code)
		_, _ = w.Write(b)
	}
	switch r.URL.Path {
	case "/v1", "/sfu/v1", "/call/sfu/v1":
	default:
		answer(404, map[string]string{"error": "not found"})
		return
	}
	if r.Method != http.MethodPost {
		answer(405, map[string]string{"error": "POST only"})
		return
	}
	body, err := io.ReadAll(io.LimitReader(r.Body, 64*1024+1))
	if err != nil || len(body) > 64*1024 {
		answer(413, map[string]string{"error": "too large"})
		return
	}
	var d struct {
		Op      string   `json:"op"`
		Ticket  string   `json:"ticket"`
		Tickets []string `json:"tickets"`
		SDP     string   `json:"sdp"`
	}
	if json.Unmarshal(body, &d) != nil {
		answer(400, map[string]string{"error": "a JSON object is required"})
		return
	}
	if d.Op == "renew" {
		n := 0
		for _, x := range d.Tickets {
			if t, err := ticket.Parse(s.cfg.secret, x, time.Now(), s.cfg.maxMembers); err == nil && t.Kind == ticket.Renew {
				s.renew(t)
				n++
			}
		}
		answer(200, map[string]any{"r": "ok", "n": n})
		return
	}
	t, err := ticket.Parse(s.cfg.secret, d.Ticket, time.Now(), s.cfg.maxMembers)
	if err != nil {
		s.st.refused.Add(1)
		answer(200, map[string]string{"r": "gone"})
		return
	}
	switch d.Op {
	case "join":
		sdpAns, err := s.join(t, d.SDP)
		switch err {
		case nil:
			answer(200, map[string]string{"r": "ok", "sdp": sdpAns})
		case errGone:
			s.st.refused.Add(1)
			answer(200, map[string]string{"r": "gone"})
		case errLimit:
			s.st.refused.Add(1)
			answer(429, map[string]string{"r": "limit"})
		default:
			s.st.refused.Add(1)
			answer(400, map[string]string{"error": "bad offer"})
		}
	case "kick":
		if t.Kind != ticket.Kick && t.Kind != ticket.End {
			answer(200, map[string]string{"r": "gone"})
			return
		}
		s.kick(t)
		answer(200, map[string]string{"r": "ok"})
	default:
		answer(400, map[string]string{"error": "unknown op"})
	}
}
