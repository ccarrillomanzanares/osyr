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
	"net/netip"
	"runtime"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/pion/rtp"
	"github.com/pion/stun/v4"

	"github.com/pion/webrtc/v4"
	"osyr.org/sfu/internal/ticket"
)

var testSecret = []byte(strings.Repeat("k", 40))

const testGroup = "00112233445566778899aabbccddeeff"

func testServer(t *testing.T) *Server { return testServerWith(t, nil) }

func testServerWith(t *testing.T, mod func(*config)) *Server {
	t.Helper()
	api, cc, err := buildAPI("127.0.0.1", 0, "", true)
	if err != nil {
		t.Fatal(err)
	}
	cfg := config{secret: testSecret, maxGroups: 8, maxMembers: 8, maxPeers: 64, minPayload: 84, maxPayload: 91,
		rateBytes: 12000, burstBytes: 12000, ratePkts: 60, burstPkts: 60, connectTimeout: 30 * time.Second,
		maxLife: time.Hour, gatherTimeout: 5 * time.Second, lease: time.Minute,
		camBytes: 75000, scrBytes: 187500, videoPPS: 250, maxVideo: 1300}
	if mod != nil {
		mod(&cfg)
	}
	return newServer(cfg, []*webrtc.API{api}, []*consentConn{cc})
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
	s.onPair(m, netip.MustParseAddrPort("198.51.100.7:40000"))
	s.onPair(m, netip.MustParseAddrPort("198.51.100.7:40000")) // the same pair again (a renomination): fine
	s.onPair(m, netip.MustParseAddrPort("198.51.100.7:40002")) // the browser settles on a better pair at the start: fine
	if m.gone.Load() {
		t.Fatal("the leg went while its pair settled")
	}
	m.firstAt = time.Now().Add(-pairSettle) // later: a check from another address
	s.onPair(m, netip.MustParseAddrPort("203.0.113.9:5000"))
	if !m.gone.Load() || peers(s) != 1 || s.st.pairSwitch.Load() != 1 {
		t.Fatalf("a late pair switch kept the leg: gone %v peers %d", m.gone.Load(), peers(s))
	}
	for i := 0; i <= pairSwitches+1; i++ {
		s.onPair(m2, netip.MustParseAddrPort(fmt.Sprintf("192.0.2.%d:1", i)))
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

// ---- consent (consent.go) ------------------------------------------------------------------------------------

type fakePeer struct {
	conn    *net.UDPConn
	pwd     string
	answer  atomic.Bool
	via     *net.UDPConn // if set, answers go out from this other socket (a forged source)
	media   atomic.Int64
	lastMed atomic.Int64 // unix nano
}

func newPeer(t *testing.T, pwd string, answer bool) *fakePeer {
	t.Helper()
	c, err := net.ListenUDP("udp4", &net.UDPAddr{IP: net.IPv4(127, 0, 0, 1)})
	if err != nil {
		t.Fatal(err)
	}
	p := &fakePeer{conn: c, pwd: pwd}
	p.answer.Store(answer)
	t.Cleanup(func() { _ = c.Close() })
	go func() {
		b := make([]byte, 1500)
		for {
			n, a, err := c.ReadFromUDPAddrPort(b)
			if err != nil {
				return
			}
			if b[0] >= 128 && b[0] <= 191 {
				p.media.Add(1)
				p.lastMed.Store(time.Now().UnixNano())
				continue
			}
			m := &stun.Message{Raw: append([]byte(nil), b[:n]...)}
			if !p.answer.Load() || m.Decode() != nil || m.Type != stun.BindingRequest {
				continue
			}
			r, err := stun.Build(m, stun.BindingSuccess, &stun.XORMappedAddress{IP: a.Addr().AsSlice(), Port: int(a.Port())},
				stun.NewShortTermIntegrity(p.pwd), stun.Fingerprint)
			if err != nil {
				continue
			}
			out := c
			if p.via != nil {
				out = p.via
			}
			_, _ = out.WriteToUDPAddrPort(r.Raw, a)
		}
	}()
	return p
}

func (p *fakePeer) addr() netip.AddrPort { return canon(p.conn.LocalAddr().(*net.UDPAddr).AddrPort()) }

// consentRig: a forwarder socket with its read loop, a leg on it and a sender of media to whatever address.
func consentRig(t *testing.T) (*Server, *consentConn, *member) {
	t.Helper()
	oe, ot := consentEvery, consentTTL
	consentEvery, consentTTL = 50*time.Millisecond, 300*time.Millisecond
	t.Cleanup(func() { consentEvery, consentTTL = oe, ot })
	u, err := net.ListenUDP("udp4", &net.UDPAddr{IP: net.IPv4(127, 0, 0, 1)})
	if err != nil {
		t.Fatal(err)
	}
	cc := newConsentConn(u)
	go func() {
		b := make([]byte, 1500)
		for {
			if _, _, err := cc.ReadFromAddrPort(b); err != nil {
				return
			}
		}
	}()
	s := &Server{}
	m := &member{cc: cc, user: "peer:fwd", pwd: "the-member-password-24ch", pairCh: make(chan netip.AddrPort, 1), done: make(chan struct{})}
	go s.consentLoop(m)
	t.Cleanup(func() { m.stop(); _ = u.Close() })
	return s, cc, m
}

func sendMedia(cc *consentConn, to netip.AddrPort, d time.Duration) {
	rtpPkt := append([]byte{0x80, 111}, make([]byte, 100)...)
	for end := time.Now().Add(d); time.Now().Before(end); time.Sleep(5 * time.Millisecond) {
		_, _ = cc.WriteToAddrPort(rtpPkt, to)
	}
}

// The selected address stops answering consent: media to it stop within consentTTL.
func TestConsentStopsMedia(t *testing.T) {
	_, cc, m := consentRig(t)
	p := newPeer(t, m.pwd, true)
	m.pairCh <- p.addr()
	go sendMedia(cc, p.addr(), 2*time.Second)
	time.Sleep(500 * time.Millisecond)
	if p.media.Load() == 0 || cc.answers.Load() == 0 {
		t.Fatalf("an answering address got no media (%d answers)", cc.answers.Load())
	}
	stopped := time.Now()
	p.answer.Store(false)
	time.Sleep(1200 * time.Millisecond)
	last := time.Unix(0, p.lastMed.Load())
	if last.Sub(stopped) > consentTTL+100*time.Millisecond {
		t.Fatalf("media went on %v after the address stopped answering", last.Sub(stopped))
	}
}

// A new address that never answers (or whose answer comes from elsewhere, or with the wrong password) never
// receives media.
func TestConsentNewAddressNeverAnswered(t *testing.T) {
	_, cc, m := consentRig(t)
	silent := newPeer(t, m.pwd, false)
	wrongPwd := newPeer(t, "not-the-password-xxxxxxx", true)
	member := newPeer(t, m.pwd, false) // the member itself: it would answer for the victim if it saw the check
	forged := newPeer(t, m.pwd, true)  // the victim's checks reach the member (worst case) who answers from its own address
	forged.via = member.conn
	for _, p := range []*fakePeer{silent, wrongPwd, forged} {
		m.pairCh <- p.addr()
		sendMedia(cc, p.addr(), 400*time.Millisecond)
		if n := p.media.Load(); n != 0 {
			t.Fatalf("%d media packets reached an address without consent", n)
		}
	}
	if cc.dropped.Load() == 0 {
		t.Fatal("nothing counted as dropped")
	}
}

// An address another live leg holds cannot be taken by a pair change.
func TestConsentAddressHasOneLeg(t *testing.T) {
	s := testServer(t)
	for _, sl := range []int{1, 2} {
		_, o := offer(t)
		if _, r := post(t, s, map[string]string{"op": "join", "ticket": tk(sl, ticket.Join, sl), "sdp": o}); r["r"] != "ok" {
			t.Fatal(r)
		}
	}
	m1, m2 := s.groups[testGroup].members[1], s.groups[testGroup].members[2]
	a := netip.MustParseAddrPort("127.0.0.1:9")
	s.onPair(m1, a)
	s.onPair(m2, a)
	if m1.gone.Load() || !m2.gone.Load() {
		t.Fatalf("two legs on one address: m1 gone %v, m2 gone %v", m1.gone.Load(), m2.gone.Load())
	}
}

// End to end with real ICE agents: the members answer the forwarder's checks and voice flows.
func TestConsentRealLegs(t *testing.T) {
	s := testServer(t)
	got := make(chan struct{}, 1000)
	var tracks []*webrtc.TrackLocalStaticRTP
	var pcs []*webrtc.PeerConnection
	for _, sl := range []int{1, 2} {
		pc, o, tr := offerTrack(t)
		pc.OnTrack(func(r *webrtc.TrackRemote, _ *webrtc.RTPReceiver) {
			for {
				if _, _, err := r.ReadRTP(); err != nil {
					return
				}
				got <- struct{}{}
			}
		})
		_, r := post(t, s, map[string]string{"op": "join", "ticket": tk(sl, ticket.Join, sl), "sdp": o})
		if r["r"] != "ok" {
			t.Fatal(r)
		}
		if err := pc.SetRemoteDescription(webrtc.SessionDescription{Type: webrtc.SDPTypeAnswer, SDP: r["sdp"].(string)}); err != nil {
			t.Fatal(err)
		}
		tracks, pcs = append(tracks, tr), append(pcs, pc)
	}
	n := 0
	for i, end := 0, time.Now().Add(15*time.Second); time.Now().Before(end) && n < 20; i++ {
		_ = tracks[0].WriteRTP(&rtp.Packet{Header: rtp.Header{Version: 2, PayloadType: 111, SequenceNumber: uint16(i),
			Timestamp: uint32(960 * i)}, Payload: make([]byte, 88)})
		select {
		case <-got:
			n++
		case <-time.After(20 * time.Millisecond):
		}
	}
	if n < 20 || s.conns[0].answers.Load() == 0 {
		t.Fatalf("got %d packets, %d consent answers, %d dropped, %v", n, s.conns[0].answers.Load(), s.conns[0].dropped.Load(), s.counts())
	}
	_ = pcs
}

func offerTrack(t *testing.T) (*webrtc.PeerConnection, string, *webrtc.TrackLocalStaticRTP) {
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
	o, _ := pc.CreateOffer(nil)
	done := webrtc.GatheringCompletePromise(pc)
	if err := pc.SetLocalDescription(o); err != nil {
		t.Fatal(err)
	}
	<-done
	t.Cleanup(func() { _ = pc.Close() })
	return pc, pc.LocalDescription().SDP, tr
}
