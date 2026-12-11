package main

// Review G6 fixes (docs/GROUP-CALLS-PLAN.md 7.6): single-use join tickets, join rates, timers that stop with the
// leg, the packet budget and size range, the ICE pair guard, the peer count after a failed join, and leases.

import (
	"bytes"
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"runtime"
	"strings"
	"testing"
	"time"

	"github.com/pion/webrtc/v4"
	"osyr.org/sfu/internal/ticket"
)

var testSecret = []byte(strings.Repeat("k", 40))

const testGroup = "00112233445566778899aabbccddeeff"

func testServer(t *testing.T) *Server {
	t.Helper()
	api, err := buildAPI("127.0.0.1", 0, 0, true, "", true)
	if err != nil {
		t.Fatal(err)
	}
	cfg := config{secret: testSecret, maxGroups: 8, maxMembers: 8, maxPeers: 64, minPayload: 84, maxPayload: 91,
		rateBytes: 12000, burstBytes: 12000, ratePkts: 60, burstPkts: 60, connectTimeout: 30 * time.Second,
		maxLife: time.Hour, gatherTimeout: 5 * time.Second, lease: time.Minute}
	return newServer(cfg, []*webrtc.API{api})
}

func tk(slot int, kind byte, n int) string {
	// n makes otherwise equal tickets different (another expiry second)
	return ticket.Make(testSecret, ticket.Ticket{Group: testGroup, Slot: slot, Max: 4, Exp: time.Now().Unix() + 60 + int64(n), Kind: kind})
}

// offer: a member's offer (one sendonly, max-1 recvonly), from a pion client on loopback.
func offer(t *testing.T) (*webrtc.PeerConnection, string) {
	t.Helper()
	se := webrtc.SettingEngine{}
	se.SetIncludeLoopbackCandidate(true)
	se.SetNetworkTypes([]webrtc.NetworkType{webrtc.NetworkTypeUDP4})
	se.SetIPFilter(func(ip net.IP) bool { return ip.IsLoopback() })
	me := &webrtc.MediaEngine{}
	if err := me.RegisterDefaultCodecs(); err != nil {
		t.Fatal(err)
	}
	pc, err := webrtc.NewAPI(webrtc.WithMediaEngine(me), webrtc.WithSettingEngine(se)).NewPeerConnection(webrtc.Configuration{})
	if err != nil {
		t.Fatal(err)
	}
	tr, _ := webrtc.NewTrackLocalStaticRTP(webrtc.RTPCodecCapability{MimeType: webrtc.MimeTypeOpus, ClockRate: 48000, Channels: 2}, "a", "s")
	if _, err := pc.AddTransceiverFromTrack(tr, webrtc.RTPTransceiverInit{Direction: webrtc.RTPTransceiverDirectionSendonly}); err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 3; i++ {
		if _, err := pc.AddTransceiverFromKind(webrtc.RTPCodecTypeAudio, webrtc.RTPTransceiverInit{Direction: webrtc.RTPTransceiverDirectionRecvonly}); err != nil {
			t.Fatal(err)
		}
	}
	o, err := pc.CreateOffer(nil)
	if err != nil {
		t.Fatal(err)
	}
	done := webrtc.GatheringCompletePromise(pc)
	if err := pc.SetLocalDescription(o); err != nil {
		t.Fatal(err)
	}
	<-done
	t.Cleanup(func() { _ = pc.Close() })
	return pc, pc.LocalDescription().SDP
}

func post(t *testing.T, s *Server, body any) (int, map[string]any) {
	t.Helper()
	b, _ := json.Marshal(body)
	w := httptest.NewRecorder()
	s.ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/v1", bytes.NewReader(b)))
	var out map[string]any
	_ = json.Unmarshal(w.Body.Bytes(), &out)
	return w.Code, out
}

func peers(s *Server) int {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.peers
}

// G6.2/G6.5: a join ticket joins once; a copy of it (seen in a log, a proxy, a screen) cannot open more legs.
func TestTicketJoinsOnce(t *testing.T) {
	s := testServer(t)
	_, o := offer(t)
	j := tk(1, ticket.Join, 0)
	if _, r := post(t, s, map[string]string{"op": "join", "ticket": j, "sdp": o}); r["r"] != "ok" {
		t.Fatalf("first join: %v", r)
	}
	_, o2 := offer(t)
	if _, r := post(t, s, map[string]string{"op": "join", "ticket": j, "sdp": o2}); r["r"] != "gone" {
		t.Fatalf("the same ticket joined again: %v", r)
	}
	if peers(s) != 1 || s.st.reused.Load() != 1 {
		t.Fatalf("peers %d reused %d", peers(s), s.st.reused.Load())
	}
	s.purgeBans() // not expired yet: still remembered
	if _, ok := s.used[strings.Split(j, ".")[6]]; !ok {
		t.Fatal("a used ticket was forgotten before it expired")
	}
}

// G6.2: joins per slot (and per group) in a minute are limited, whatever tickets the caller holds.
func TestJoinRate(t *testing.T) {
	s := testServer(t)
	for i := 0; i < joinsPerSlot; i++ {
		if err := s.admit(must(t, tk(2, ticket.Join, i))); err != nil {
			t.Fatalf("join %d refused: %v", i, err)
		}
	}
	if err := s.admit(must(t, tk(2, ticket.Join, 99))); err != errLimit {
		t.Fatalf("slot over its rate: %v", err)
	}
	n := 0
	for sl := 3; sl < 40 && s.admit(must(t, tk(sl, ticket.Join, sl))) == nil; sl++ {
		n++
	}
	if n+joinsPerSlot != joinsPerMember*4 {
		t.Fatalf("group allowed %d joins, want %d", n+joinsPerSlot, joinsPerMember*4)
	}
}

func must(t *testing.T, s string) ticket.Ticket {
	t.Helper()
	x, err := ticket.Parse(testSecret, s, time.Now(), 8)
	if err != nil {
		t.Fatal(err)
	}
	return x
}

// G6.2: a leg's timers stop when it leaves; no goroutine sleeps for the longest call per join.
func TestNoSleepersAfterLeave(t *testing.T) {
	s := testServer(t)
	s.cfg.maxPeers = 1000
	runtime.GC()
	time.Sleep(200 * time.Millisecond)
	base := runtime.NumGoroutine()
	for i := 0; i < 12; i++ {
		c, o := offer(t)
		sl := 1 + i%3
		if _, r := post(t, s, map[string]string{"op": "join", "ticket": tk(sl, ticket.Join, i), "sdp": o}); r["r"] != "ok" {
			t.Fatalf("join %d: %v", i, r)
		}
		post(t, s, map[string]string{"op": "kick", "ticket": tk(0, ticket.End, i)})
		_ = c.Close()
		s.mu.Lock()
		s.banned = map[string]time.Time{}
		s.mu.Unlock()
	}
	time.Sleep(2 * time.Second)
	if g := runtime.NumGoroutine() - base; g > 8 {
		t.Fatalf("%d goroutines left after 12 legs came and went", g)
	}
	if peers(s) != 0 {
		t.Fatalf("peers %d", peers(s))
	}
}

// G6.3: a sender gets ~60 packets per second whatever their size, and only payloads of a sealed frame's size.
func TestPacketBudget(t *testing.T) {
	s := testServer(t)
	m := &member{tokens: float64(s.cfg.burstBytes), pkts: float64(s.cfg.burstPkts), last: time.Now()}
	ok := 0
	for i := 0; i < 1000; i++ {
		if m.spend(12+84+packetOverhead, &s.cfg) {
			ok++
		}
	}
	if ok > 61 {
		t.Fatalf("%d small packets passed in an instant", ok)
	}
	for n, want := range map[int]bool{0: false, 1: false, 83: false, 84: true, 91: true, 92: false, 256: false} {
		if s.cfg.payloadOK(n) != want {
			t.Fatalf("payload %d: %v", n, !want)
		}
	}
}

// G6.1: the remote address of a leg may change only while the browser settles its pair (the first seconds, a few
// times); a later change (a replayed or spoofed binding request from elsewhere) closes the leg, as do many changes.
func TestPairSwitchClosesLeg(t *testing.T) {
	s := testServer(t)
	for _, sl := range []int{1, 2} {
		_, o := offer(t)
		if _, r := post(t, s, map[string]string{"op": "join", "ticket": tk(sl, ticket.Join, sl), "sdp": o}); r["r"] != "ok" {
			t.Fatal(r)
		}
	}
	m, m2 := s.groups[testGroup].members[1], s.groups[testGroup].members[2]
	s.onPair(m, "198.51.100.7:40000")
	s.onPair(m, "198.51.100.7:40000") // the same pair again (a renomination): fine
	s.onPair(m, "198.51.100.7:40002") // the browser settles on a better pair at the start: fine
	if m.gone.Load() {
		t.Fatal("the leg went while its pair settled")
	}
	m.firstAt = time.Now().Add(-pairSettle) // later: a check from another address
	s.onPair(m, "203.0.113.9:5000")
	if !m.gone.Load() || peers(s) != 1 || s.st.pairSwitch.Load() != 1 {
		t.Fatalf("a late pair switch kept the leg: gone %v peers %d", m.gone.Load(), peers(s))
	}
	for i := 0; i <= pairSwitches+1; i++ {
		s.onPair(m2, fmt.Sprintf("192.0.2.%d:1", i))
	}
	if !m2.gone.Load() || peers(s) != 0 {
		t.Fatal("endless early switches kept the leg")
	}
}

// G6.6: a join that fails after the connection exists leaves the peer count exact (never counted out twice).
func TestFailedJoinKeepsCount(t *testing.T) {
	s := testServer(t)
	s.cfg.gatherTimeout = 0 // every join fails at the end of newMember (or passes, if gathering wins the race)
	ok := 0
	for i := 0; i < 10; i++ {
		_, o := offer(t)
		if _, r := post(t, s, map[string]string{"op": "join", "ticket": tk(1+i%3, ticket.Join, i), "sdp": o}); r["r"] == "ok" {
			ok++
		}
	}
	time.Sleep(500 * time.Millisecond) // the closes' state handlers have run
	s.mu.Lock()
	g := s.groups[testGroup]
	s.mu.Unlock()
	live := 0
	if g != nil {
		live = len(g.members)
	}
	if peers(s) != live {
		t.Fatalf("peers %d, live legs %d (%d joins ok)", peers(s), live, ok)
	}
}

// G6.4: a leg the call server stopped renewing goes; a renewed one stays.
func TestLeases(t *testing.T) {
	s := testServer(t)
	s.cfg.lease = 300 * time.Millisecond
	for _, sl := range []int{1, 2} {
		_, o := offer(t)
		if _, r := post(t, s, map[string]string{"op": "join", "ticket": tk(sl, ticket.Join, sl), "sdp": o}); r["r"] != "ok" {
			t.Fatal(r)
		}
	}
	time.Sleep(200 * time.Millisecond)
	_, r := post(t, s, map[string]any{"op": "renew", "tickets": []string{tk(1, ticket.Renew, 0), tk(2, ticket.Join, 50), "junk"}})
	if r["n"] != float64(1) {
		t.Fatalf("renew: %v", r)
	}
	time.Sleep(200 * time.Millisecond)
	s.expireLeases()
	g := s.groups[testGroup]
	g.mu.RLock()
	_, one := g.members[1]
	_, two := g.members[2]
	g.mu.RUnlock()
	if !one || two || peers(s) != 1 {
		t.Fatalf("renewed kept %v, unrenewed kept %v, peers %d", one, two, peers(s))
	}
}

// G6.9: the profiler binds loopback only.
func TestProfilerLoopbackOnly(t *testing.T) {
	for a, ok := range map[string]bool{"127.0.0.1:6060": true, "[::1]:6060": true, ":6060": false, "0.0.0.0:6060": false,
		"localhost:6060": false, "198.51.100.1:6060": false, "127.0.0.1": false} {
		if (loopbackOnly(a) == nil) != ok {
			t.Fatalf("%s: %v", a, !ok)
		}
	}
}
