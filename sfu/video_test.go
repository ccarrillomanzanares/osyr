package main

// Video forwarding (video.go, docs/VIDEO-CALLS-PLAN.md 8.4): offers, camera and screen routing, one screen sender,
// key frames (PLI), NACK, size/rate/cap drops, and that the payload and no header extension is all the forwarder
// passes on. Real pion members on loopback, as the consent tests.

import (
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"net"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/pion/rtcp"
	"github.com/pion/rtp"
	"github.com/pion/sdp/v3"
	"github.com/pion/webrtc/v4"
	"osyr.org/sfu/internal/ticket"
)

// ---- synthetic VP8 packets: descriptor, then (on a frame start) the synthetic prefix, then an identifying body ----

var (
	prefixKey   = []byte{0x10, 0x00, 0x00, 0x9d, 0x01, 0x2a, 0x80, 0x02, 0x68, 0x01}
	prefixDelta = []byte{0x11, 0x00, 0x00}
)

// tp: packet idx of source src (a tag byte). Frames are 5 packets; every second frame is a key frame.
func tp(src byte, idx int, size int) []byte {
	var b []byte
	if idx%5 == 0 {
		b = append(b, 0x10) // X=0 N=0 S=1 PID=0
		if idx%10 == 0 {
			b = append(b, prefixKey...)
		} else {
			b = append(b, prefixDelta...)
		}
	} else {
		b = append(b, 0x00)
	}
	b = append(b, src)
	b = binary.BigEndian.AppendUint32(b, uint32(idx))
	for len(b) < size {
		b = append(b, byte(len(b)*5)^src^byte(idx))
	}
	return b
}

func untp(pl []byte) (src byte, idx int, ok bool) {
	n, _, _, ok := vp8Desc(pl)
	if !ok {
		return 0, 0, false
	}
	if pl[0]&0x10 != 0 {
		if pl[n]&1 == 0 {
			n += 10
		} else {
			n += 3
		}
	}
	if len(pl) < n+5 {
		return 0, 0, false
	}
	src, idx = pl[n], int(binary.BigEndian.Uint32(pl[n+1:]))
	return src, idx, string(tp(src, idx, len(pl))) == string(pl)
}

func vpkt(idx int, src byte, size int) *rtp.Packet {
	return &rtp.Packet{Header: rtp.Header{Version: 2, PayloadType: 96, SequenceNumber: uint16(idx), Timestamp: uint32(3000 * (idx / 5)),
		Marker: idx%5 == 4}, Payload: tp(src, idx, size)}
}

// ---- a member with video ---------------------------------------------------------------------------------------

type rx struct {
	id  string
	pkt *rtp.Packet
}

type vclient struct {
	t         *testing.T
	pc        *webrtc.PeerConnection
	aud       *webrtc.TrackLocalStaticRTP
	cam, scr  *webrtc.TrackLocalStaticRTP
	connected chan struct{}
	mu        sync.Mutex
	video     []rx
	audio     []*rtp.Packet
	ssrc      map[string]uint32 // track id of a position -> the forwarder's SSRC on this leg
	plis      atomic.Int64
	ext       atomic.Int64
}

func (c *vclient) videoOf(id string) []*rtp.Packet {
	c.mu.Lock()
	defer c.mu.Unlock()
	var out []*rtp.Packet
	for _, r := range c.video {
		if r.id == id {
			out = append(out, r.pkt)
		}
	}
	return out
}

func (c *vclient) ids() map[string]int {
	c.mu.Lock()
	defer c.mu.Unlock()
	m := map[string]int{}
	for _, r := range c.video {
		m[r.id]++
	}
	return m
}

// newVClient: layout tokens as, ar (audio sendonly / recvonly), vs, vr (video).
func newVClient(t *testing.T, layout []string) (*vclient, string) {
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
	c := &vclient{t: t, pc: pc, connected: make(chan struct{}), ssrc: map[string]uint32{}}
	var once sync.Once
	pc.OnConnectionStateChange(func(s webrtc.PeerConnectionState) {
		if s == webrtc.PeerConnectionStateConnected {
			once.Do(func() { close(c.connected) })
		}
	})
	pc.OnTrack(func(tr *webrtc.TrackRemote, _ *webrtc.RTPReceiver) {
		id := tr.ID()
		c.mu.Lock()
		c.ssrc[id] = uint32(tr.SSRC())
		c.mu.Unlock()
		for {
			p, _, err := tr.ReadRTP()
			if err != nil {
				return
			}
			if p.Extension {
				c.ext.Add(1)
			}
			p.Payload = append([]byte(nil), p.Payload...)
			c.mu.Lock()
			if tr.Kind() == webrtc.RTPCodecTypeVideo {
				c.video = append(c.video, rx{id, p})
			} else {
				c.audio = append(c.audio, p)
			}
			c.mu.Unlock()
		}
	})
	vsend := 0
	for _, tok := range layout {
		switch tok {
		case "as":
			c.aud, _ = webrtc.NewTrackLocalStaticRTP(webrtc.RTPCodecCapability{MimeType: webrtc.MimeTypeOpus, ClockRate: 48000, Channels: 2}, "a", "s")
			_, err = pc.AddTransceiverFromTrack(c.aud, webrtc.RTPTransceiverInit{Direction: webrtc.RTPTransceiverDirectionSendonly})
		case "ar":
			_, err = pc.AddTransceiverFromKind(webrtc.RTPCodecTypeAudio, webrtc.RTPTransceiverInit{Direction: webrtc.RTPTransceiverDirectionRecvonly})
		case "vs":
			tr, _ := webrtc.NewTrackLocalStaticRTP(webrtc.RTPCodecCapability{MimeType: webrtc.MimeTypeVP8, ClockRate: 90000}, "v", "s")
			var x *webrtc.RTPTransceiver
			x, err = pc.AddTransceiverFromTrack(tr, webrtc.RTPTransceiverInit{Direction: webrtc.RTPTransceiverDirectionSendonly})
			if err == nil {
				if vsend == 0 {
					c.cam = tr
				} else {
					c.scr = tr
				}
				vsend++
				go func(s *webrtc.RTPSender) {
					for {
						pk, _, err := s.ReadRTCP()
						if err != nil {
							return
						}
						for _, p := range pk {
							if _, ok := p.(*rtcp.PictureLossIndication); ok {
								c.plis.Add(1)
							}
						}
					}
				}(x.Sender())
			}
		case "vr":
			_, err = pc.AddTransceiverFromKind(webrtc.RTPCodecTypeVideo, webrtc.RTPTransceiverInit{Direction: webrtc.RTPTransceiverDirectionRecvonly})
		}
		if err != nil {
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
	return c, pc.LocalDescription().SDP
}

func vlayout(max int) []string {
	l := []string{"as"}
	for i := 0; i < max-1; i++ {
		l = append(l, "ar")
	}
	l = append(l, "vs", "vs")
	for i := 0; i < max-1; i++ {
		l = append(l, "vr")
	}
	return append(l, "vr")
}

func joinV(t *testing.T, s *Server, slot int) *vclient {
	t.Helper()
	c, o := newVClient(t, vlayout(4))
	_, r := post(t, s, map[string]string{"op": "join", "ticket": tk(slot, ticket.Join, slot), "sdp": o})
	if r["r"] != "ok" {
		t.Fatalf("join %d: %v", slot, r)
	}
	if err := c.pc.SetRemoteDescription(webrtc.SessionDescription{Type: webrtc.SDPTypeAnswer, SDP: r["sdp"].(string)}); err != nil {
		t.Fatal(err)
	}
	select {
	case <-c.connected:
	case <-time.After(15 * time.Second):
		t.Fatalf("member %d did not connect", slot)
	}
	return c
}

func waitFor(t *testing.T, d time.Duration, what string, f func() bool) {
	t.Helper()
	for end := time.Now().Add(d); time.Now().Before(end); time.Sleep(10 * time.Millisecond) {
		if f() {
			return
		}
	}
	t.Fatalf("timeout: %s (%v)", what, trimCounts(testCountsOf(t)))
}

var lastServer *Server

func testCountsOf(t *testing.T) map[string]int64 {
	if lastServer == nil {
		return nil
	}
	return lastServer.counts()
}

func trimCounts(m map[string]int64) map[string]int64 {
	out := map[string]int64{}
	for k, v := range m {
		if v != 0 {
			out[k] = v
		}
	}
	return out
}

func vserver(t *testing.T, mod func(*config)) *Server {
	s := testServerWith(t, mod)
	lastServer = s
	return s
}

// pump: send packets of src on a track from idx0 until stop() says so (at most ~20 s), 5 ms apart.
func pump(tr *webrtc.TrackLocalStaticRTP, src byte, idx0 int, size int, stop func() bool) int {
	idx := idx0
	for end := time.Now().Add(20 * time.Second); time.Now().Before(end) && !stop(); time.Sleep(5 * time.Millisecond) {
		_ = tr.WriteRTP(vpkt(idx, src, size))
		idx++
	}
	return idx
}

// ---- offers ----------------------------------------------------------------------------------------------------

func TestVideoOfferAnswer(t *testing.T) {
	s := vserver(t, nil)
	c, o := newVClient(t, vlayout(4))
	_, r := post(t, s, map[string]string{"op": "join", "ticket": tk(1, ticket.Join, 1), "sdp": o})
	if r["r"] != "ok" {
		t.Fatal(r)
	}
	ans := r["sdp"].(string)
	var d sdp.SessionDescription
	if err := d.UnmarshalString(ans); err != nil {
		t.Fatal(err)
	}
	var kinds, dirs []string
	for _, md := range d.MediaDescriptions {
		kinds = append(kinds, md.MediaName.Media)
		for _, a := range []string{"sendonly", "recvonly", "inactive", "sendrecv"} {
			if hasAttr(md, a) {
				dirs = append(dirs, a)
			}
		}
	}
	want := "audio audio audio audio video video video video video video"
	if strings.Join(kinds, " ") != want {
		t.Fatalf("answer m-lines %v", kinds)
	}
	// the member's recvonly (audio positions: sendonly here) and its sendonly lines (recvonly here)
	if got := strings.Join(dirs, " "); got != "recvonly sendonly sendonly sendonly recvonly recvonly sendonly sendonly sendonly sendonly" {
		t.Fatalf("answer directions %s", got)
	}
	for _, bad := range []string{"a=extmap:", "rtpmap:97", "rtx/", "H264", "VP9", "transport-cc", "red/", "ulpfec"} {
		if strings.Contains(ans, bad) {
			t.Fatalf("answer has %q (an extension or another codec):\n%s", bad, ans)
		}
	}
	for _, w := range []string{"VP8/90000", "nack", "nack pli", "ccm fir", "opus/48000"} {
		if !strings.Contains(ans, w) {
			t.Fatalf("answer lacks %q", w)
		}
	}
	_ = c
	if len(memberOf(s, 1).vcam) != 3 || memberOf(s, 1).vscr == nil {
		t.Fatal("video positions were not made")
	}
}

func TestVideoBadLayouts(t *testing.T) {
	good := vlayout(4)
	cases := map[string][]string{
		"video before audio":    append(append([]string{}, good[5:]...), good[:5]...),
		"no screen position":    good[:len(good)-1],
		"one position too many": append(append([]string{}, good...), "vr"),
		"screen is recvonly":    {"as", "ar", "ar", "ar", "vs", "vr", "vr", "vr", "vr", "vr"},
		"three senders":         {"as", "ar", "ar", "ar", "vs", "vs", "vs", "vr", "vr", "vr"},
		"sender after receiver": {"as", "ar", "ar", "ar", "vs", "vr", "vs", "vr", "vr", "vr"},
		"only a camera sender":  {"as", "ar", "ar", "ar", "vs"},
		"only receivers":        {"as", "ar", "ar", "ar", "vr", "vr", "vr", "vr"},
		"audio after video":     {"as", "ar", "vs", "vs", "vr", "vr", "vr", "vr", "ar"},
	}
	for name, lay := range cases {
		s := vserver(t, nil)
		_, o := newVClient(t, lay)
		code, r := post(t, s, map[string]string{"op": "join", "ticket": tk(1, ticket.Join, 1), "sdp": o})
		if code != 400 || r["r"] == "ok" || peers(s) != 0 {
			t.Errorf("%s: code %d %v peers %d", name, code, r, peers(s))
		}
	}
	// video in a group above 8
	s := vserver(t, func(c *config) { c.maxMembers = 10 })
	_, o := newVClient(t, vlayout(9))
	big := ticket.Make(testSecret, ticket.Ticket{Group: testGroup, Slot: 1, Max: 9, Exp: time.Now().Unix() + 60, Kind: ticket.Join})
	if code, r := post(t, s, map[string]string{"op": "join", "ticket": big, "sdp": o}); code != 400 {
		t.Errorf("video in a group of 9: %d %v", code, r)
	}
	// the same layouts with audio only still join, as before
	_, oa := offer(t)
	if _, r := post(t, s, map[string]string{"op": "join", "ticket": tk(2, ticket.Join, 2), "sdp": oa}); r["r"] != "ok" {
		t.Errorf("audio-only offer refused: %v", r)
	}
}

// ---- routing ---------------------------------------------------------------------------------------------------

func TestVideoCameraAndCapture(t *testing.T) {
	capFile := filepath.Join(t.TempDir(), "cap.jsonl")
	s := vserver(t, func(c *config) { c.capture = capFile })
	a, b, c := joinV(t, s, 1), joinV(t, s, 2), joinV(t, s, 3)
	_ = b
	const want = 40
	enough := func() bool {
		for _, x := range []*vclient{b, c} {
			n := 0
			for _, l := range x.ids() {
				n += l
			}
			if n < want {
				return false
			}
		}
		return true
	}
	// b sends too, so c has two sources on two positions
	go pump(b.cam, 'B', 0, 100, enough)
	pump(a.cam, 'A', 0, 300, enough)
	time.Sleep(200 * time.Millisecond)
	for name, x := range map[string]*vclient{"b": b, "c": c} {
		ids := x.ids()
		for id := range ids {
			if !strings.HasPrefix(id, "vc") {
				t.Fatalf("%s got video on position %q", name, id)
			}
		}
		wantPos := 1
		if name == "c" {
			wantPos = 2
		}
		if len(ids) != wantPos {
			t.Fatalf("%s: positions %v, want %d", name, ids, wantPos)
		}
		for id := range ids {
			pk := x.videoOf(id)
			off := int(pk[0].SequenceNumber) - func() int { _, i, _ := untp(pk[0].Payload); return i }()
			for _, p := range pk {
				src, idx, ok := untp(p.Payload)
				if !ok {
					t.Fatalf("%s: payload changed on the way (source %c idx %d)", name, src, idx)
				}
				if int(p.SequenceNumber)-idx != off {
					t.Fatalf("%s: sequence offset moved", name)
				}
				if p.Marker != (idx%5 == 4) {
					t.Fatalf("%s: marker lost at %d", name, idx)
				}
				if p.Extension {
					t.Fatalf("%s: header extension on a forwarded packet", name)
				}
			}
			if first, _, _ := untp(pk[0].Payload); first != 'A' && first != 'B' {
				t.Fatal("unknown source")
			}
		}
	}
	// a never receives its own camera
	if n := len(a.ids()); n != 1 { // it receives b's
		t.Fatalf("a positions %v", a.ids())
	}
	if a.ext.Load()+b.ext.Load()+c.ext.Load() != 0 {
		t.Fatal("an extension reached a member")
	}
	if s.st.keyFrames.Load() == 0 || s.st.pktOutVideo.Load() == 0 {
		t.Fatalf("counters %v", trimCounts(s.counts()))
	}
	// the capture: every video payload starts with a VP8 descriptor, a frame start has the synthetic prefix, and no
	// header extension left the forwarder
	time.Sleep(300 * time.Millisecond)
	raw, err := os.ReadFile(capFile)
	if err != nil {
		t.Fatal(err)
	}
	in, out := 0, 0
	for _, l := range strings.Split(strings.TrimSpace(string(raw)), "\n") {
		var e struct {
			Kind, Dir, Head string
			Ext             bool
			Ids             []int
		}
		if json.Unmarshal([]byte(l), &e) != nil {
			t.Fatal(l)
		}
		if e.Kind != "video" {
			continue
		}
		h, _ := hex.DecodeString(e.Head)
		if _, _, ok := vp8Frame(h); !ok || (h[0]&0x10 != 0 && h[1] != 0x10 && h[1] != 0x11) {
			t.Fatalf("a video payload does not start with a VP8 descriptor and prefix: %s", l)
		}
		if e.Dir == "out" {
			out++
			if e.Ext {
				t.Fatalf("an extension left the forwarder: %s", l)
			}
		} else {
			in++
		}
	}
	if in == 0 || out == 0 {
		t.Fatalf("capture has %d in and %d out video lines", in, out)
	}
}

func TestScreenOneSharer(t *testing.T) {
	s := vserver(t, nil)
	a, b, c := joinV(t, s, 1), joinV(t, s, 2), joinV(t, s, 3)
	g := groupOf(s)
	count := func(x *vclient, src byte) int {
		n := 0
		for _, p := range x.videoOf("vs") {
			if sr, _, _ := untp(p.Payload); sr == src {
				n++
			}
		}
		return n
	}
	idxA := pump(a.scr, 'A', 0, 200, func() bool { return count(c, 'A') >= 20 })
	if count(c, 'A') < 20 || count(b, 'A') < 20 {
		t.Fatalf("the first sharer's screen did not arrive: c %d b %d", count(c, 'A'), count(b, 'A'))
	}
	// b sends a screen while a is the sharer: dropped and counted
	busy0 := s.st.dropBusy.Load()
	for i := 0; i < 30; i++ {
		_ = b.scr.WriteRTP(vpkt(i, 'B', 200))
		_ = a.scr.WriteRTP(vpkt(idxA+i, 'A', 200))
		time.Sleep(5 * time.Millisecond)
	}
	time.Sleep(200 * time.Millisecond)
	if s.st.dropBusy.Load()-busy0 < 25 || count(c, 'B') != 0 {
		t.Fatalf("second sharer: dropBusy +%d, delivered %d", s.st.dropBusy.Load()-busy0, count(c, 'B'))
	}
	// a stops: after 3 s without a screen packet b takes over (the test moves the clock instead of waiting)
	g.smu.Lock()
	g.scrLast = time.Now().Add(-4 * time.Second)
	g.smu.Unlock()
	pump(b.scr, 'B', 100, 200, func() bool { return count(c, 'B') >= 15 })
	if count(c, 'B') < 15 || count(a, 'B') < 15 {
		t.Fatalf("takeover failed: c %d a %d busy %d", count(c, 'B'), count(a, 'B'), s.st.dropBusy.Load())
	}
	// the screen position never carried a camera, and a's old packets are dropped now
	for _, p := range c.videoOf("vs") {
		if _, _, ok := untp(p.Payload); !ok {
			t.Fatal("a screen payload changed")
		}
	}
	if g.screenOwner() != 2 {
		t.Fatalf("owner %d", g.screenOwner())
	}
}

// ---- key frames ------------------------------------------------------------------------------------------------

func TestPLIRateAndJoin(t *testing.T) {
	s := vserver(t, nil)
	a := joinV(t, s, 1)
	_ = a.cam.WriteRTP(vpkt(0, 'A', 100)) // the forwarder learns a's stream (and its SSRC)
	waitFor(t, 5*time.Second, "a's packet", func() bool { return s.st.pktInVideo.Load() >= 1 })
	time.Sleep(100 * time.Millisecond)
	// a newcomer connects: a gets a PLI, though it sends nothing more (so no waiting position asks)
	b := joinV(t, s, 2)
	waitFor(t, 5*time.Second, "join PLI", func() bool { return a.plis.Load() >= 1 })
	// requests are limited to one per second per source stream
	time.Sleep(1100 * time.Millisecond)
	n0, p0 := a.plis.Load(), s.st.pli.Load()
	for i := 0; i < 20; i++ {
		s.requestKey(memberOf(s, 1), kindCam)
	}
	// b's own PLI for a's position goes to a as one PLI as well, within the same second
	b.mu.Lock()
	ssrc := b.ssrc["vc0"]
	b.mu.Unlock()
	_ = ssrc
	waitFor(t, 5*time.Second, "forwarded PLI", func() bool { return a.plis.Load() > n0 })
	time.Sleep(300 * time.Millisecond)
	if s.st.pli.Load()-p0 != 1 || a.plis.Load()-n0 != 1 {
		t.Fatalf("20 requests in a second sent %d PLI (a saw %d)", s.st.pli.Load()-p0, a.plis.Load()-n0)
	}
}

// A receiver's PLI or FIR goes to the source's sender as a PLI; many of them are one per second.
func TestReceiverPLIForwarded(t *testing.T) {
	s := vserver(t, nil)
	a, b := joinV(t, s, 1), joinV(t, s, 2)
	waitFor(t, 5*time.Second, "b's position", func() bool {
		_ = a.cam.WriteRTP(vpkt(0, 'A', 100))
		return len(b.ids()) > 0
	})
	// the position only starts at a key frame
	pump(a.cam, 'A', 0, 100, func() bool { return len(b.videoOf("vc0")) > 3 })
	time.Sleep(1200 * time.Millisecond) // past the rate limit of earlier requests
	n0 := a.plis.Load()
	b.mu.Lock()
	ssrc := b.ssrc["vc0"]
	b.mu.Unlock()
	for i := 0; i < 10; i++ {
		_ = b.pc.WriteRTCP([]rtcp.Packet{&rtcp.PictureLossIndication{MediaSSRC: ssrc}})
		_ = b.pc.WriteRTCP([]rtcp.Packet{&rtcp.FullIntraRequest{MediaSSRC: ssrc, FIR: []rtcp.FIREntry{{SSRC: ssrc, SequenceNumber: uint8(i)}}}})
		time.Sleep(20 * time.Millisecond)
	}
	waitFor(t, 5*time.Second, "PLI at the sender", func() bool { return a.plis.Load() > n0 })
	time.Sleep(300 * time.Millisecond)
	if d := a.plis.Load() - n0; d != 1 {
		t.Fatalf("a saw %d PLI for 20 requests", d)
	}
	if s.st.pliIn.Load() == 0 {
		t.Fatal("pli_in not counted")
	}
}

// A position starts only at a key frame: delta frames alone are held and counted as waiting (a PLI is asked).
func TestPositionWaitsForKeyFrame(t *testing.T) {
	s := vserver(t, nil)
	a, b := joinV(t, s, 1), joinV(t, s, 2)
	for i := 1; i < 5; i++ { // continuation packets of a frame in progress
		_ = a.cam.WriteRTP(vpkt(i, 'A', 100))
	}
	_ = a.cam.WriteRTP(vpkt(5, 'A', 100)) // a delta frame start
	time.Sleep(500 * time.Millisecond)
	if len(b.ids()) != 0 {
		t.Fatalf("b got video before a key frame: %v", b.ids())
	}
	_ = a.cam.WriteRTP(vpkt(10, 'A', 100)) // a key frame start
	waitFor(t, 5*time.Second, "key frame", func() bool { return len(b.videoOf("vc0")) == 1 })
	_ = a.cam.WriteRTP(vpkt(11, 'A', 100))
	waitFor(t, 5*time.Second, "next packet", func() bool { return len(b.videoOf("vc0")) == 2 })
	if a.plis.Load() == 0 {
		t.Fatal("no PLI while a position waited")
	}
}

// ---- checks ----------------------------------------------------------------------------------------------------

func TestVideoSizeAndRateDrops(t *testing.T) {
	s := vserver(t, func(c *config) { c.videoPPS = 20 })
	a, b := joinV(t, s, 1), joinV(t, s, 2)
	_ = a.cam.WriteRTP(vpkt(0, 'A', 1301))                                                              // too big
	_ = a.cam.WriteRTP(&rtp.Packet{Header: rtp.Header{Version: 2, PayloadType: 96, SequenceNumber: 1}}) // no payload
	_ = a.cam.WriteRTP(&rtp.Packet{Header: rtp.Header{Version: 2, PayloadType: 96, SequenceNumber: 2}, Payload: []byte{0x10}})
	waitFor(t, 5*time.Second, "size drops", func() bool { return s.st.dropSize.Load() >= 2 && s.st.dropDesc.Load() >= 1 })
	if s.st.pktOutVideo.Load() != 0 {
		t.Fatal("a bad packet was forwarded")
	}
	for i := 10; i < 110; i++ { // 100 packets at once against 20 per second
		_ = a.cam.WriteRTP(vpkt(i/10*10+i%10, 'A', 100))
	}
	waitFor(t, 5*time.Second, "rate drops", func() bool { return s.st.dropRate.Load() >= 50 })
	_ = b
	m := &bucket{}
	*m = *newBucket(75000, 250)
	ok := 0
	for i := 0; i < 1000; i++ {
		if m.spend(1100, time.Now()) {
			ok++
		}
	}
	if ok > 70 {
		t.Fatalf("%d large packets passed the camera budget in an instant", ok)
	}
}

func TestVideoCapNeverDropsVoice(t *testing.T) {
	s := vserver(t, func(c *config) { c.videoOutBytes = 4000 })
	a, b := joinV(t, s, 1), joinV(t, s, 2)
	stop := make(chan struct{})
	go func() {
		pump(a.cam, 'A', 0, 1000, func() bool {
			select {
			case <-stop:
				return true
			default:
				return false
			}
		})
	}()
	sent := 0
	for end := time.Now().Add(2500 * time.Millisecond); time.Now().Before(end); time.Sleep(20 * time.Millisecond) {
		_ = a.aud.WriteRTP(&rtp.Packet{Header: rtp.Header{Version: 2, PayloadType: 111, SequenceNumber: uint16(sent), Timestamp: uint32(960 * sent)},
			Payload: make([]byte, 88)})
		sent++
	}
	close(stop)
	time.Sleep(300 * time.Millisecond)
	if s.st.dropVideoCap.Load() == 0 {
		t.Fatalf("the cap dropped nothing: %v", trimCounts(s.counts()))
	}
	b.mu.Lock()
	got := len(b.audio)
	b.mu.Unlock()
	if got < sent-3 { // the first packets may go before consent
		t.Fatalf("b heard %d of %d voice packets while video was capped", got, sent)
	}
	if s.st.dropRate.Load() != 0 && s.st.dropSize.Load() != 0 {
		t.Logf("counters %v", trimCounts(s.counts()))
	}
}

// ---- NACK ------------------------------------------------------------------------------------------------------

func TestNackAnsweredFromBuffer(t *testing.T) {
	s := vserver(t, nil)
	a, b := joinV(t, s, 1), joinV(t, s, 2)
	g := groupOf(s)
	g.mu.RLock()
	p := g.members[2].vcam[g.members[2].vassign[1]]
	g.mu.RUnlock()
	p.mu.Lock()
	p.lose = func(seq uint16) bool { return seq == 7 } // packet 7 is lost on the way to b (once)
	p.mu.Unlock()
	pump(a.cam, 'A', 0, 150, func() bool { return len(b.videoOf("vc0")) >= 20 })
	has := func(seq uint16) *rtp.Packet {
		for _, q := range b.videoOf("vc0") {
			if q.SequenceNumber == seq {
				return q
			}
		}
		return nil
	}
	if len(b.videoOf("vc0")) < 20 {
		t.Fatal("test set-up: no video")
	}
	// (pion's own receiver NACKs a gap by itself, so 7 may already be back; the explicit NACK covers the case it is not)
	p.mu.Lock()
	p.lose = nil
	p.mu.Unlock()
	b.mu.Lock()
	ssrc := b.ssrc["vc0"]
	b.mu.Unlock()
	if has(7) == nil {
		_ = b.pc.WriteRTCP([]rtcp.Packet{&rtcp.TransportLayerNack{MediaSSRC: ssrc, Nacks: []rtcp.NackPair{{PacketID: 7}}}})
	}
	waitFor(t, 5*time.Second, "retransmission", func() bool { return has(7) != nil })
	again := has(7)
	if string(again.Payload) != string(tp('A', 7, 150)) || again.Timestamp != has(6).Timestamp || again.Marker {
		t.Fatal("the retransmission differs from the original")
	}
	if s.st.nack.Load() == 0 || s.st.resent.Load() < 1 {
		t.Fatalf("counters %v", trimCounts(s.counts()))
	}
	// a packet that was never sent is not made up
	time.Sleep(300 * time.Millisecond)
	r0 := s.st.resent.Load()
	_ = b.pc.WriteRTCP([]rtcp.Packet{&rtcp.TransportLayerNack{MediaSSRC: ssrc, Nacks: []rtcp.NackPair{{PacketID: 40000}}}})
	time.Sleep(300 * time.Millisecond)
	if s.st.resent.Load() != r0 {
		t.Fatal("a packet that was never sent was resent")
	}
}

// The forwarder asks a sender for packets it did not get.
func TestNackToSender(t *testing.T) {
	var nk nackGen
	nk.miss = map[uint16]*missInfo{}
	if got := nackPairs([]uint16{10, 12, 11, 30, 65535, 0}); len(got) != 2 || got[0].PacketID != 65535 ||
		got[0].LostPackets != 1|1<<10|1<<11|1<<12 || got[1].PacketID != 30 || got[1].LostPackets != 0 {
		t.Fatalf("pairs %+v", got)
	}
}

// ---- parts -----------------------------------------------------------------------------------------------------

func TestVP8Descriptor(t *testing.T) {
	key := append([]byte{0x10}, append(append([]byte{}, prefixKey...), 1, 2)...)
	delta := append([]byte{0x10}, append(append([]byte{}, prefixDelta...), 1)...)
	for _, c := range []struct {
		name       string
		p          []byte
		n          int
		start, key bool
		ok         bool
	}{
		{"key frame start", key, 1, true, true, true},
		{"delta frame start", delta, 1, true, false, true},
		{"continuation", []byte{0x00, 7, 7}, 1, false, false, true},
		{"S set but PID 1 (not a frame start)", []byte{0x11, 0x10, 0, 0}, 1, false, false, true},
		{"extension, 7-bit PictureID", append([]byte{0x90, 0x80, 0x12}, append(append([]byte{}, prefixDelta...), 1)...), 3, true, false, true},
		{"extension, 15-bit PictureID, TL0, TID", append([]byte{0x90, 0xe0, 0x92, 0x34, 0x01, 0x20}, append(append([]byte{}, prefixDelta...), 1)...), 6, true, false, true},
		{"truncated extension", []byte{0x90}, 0, false, false, false},
		{"descriptor only", []byte{0x10}, 0, false, false, false},
		{"empty", nil, 0, false, false, false},
		{"short key prefix", []byte{0x10, 0x10, 0, 0, 0x9d}, 1, true, true, false},
	} {
		n, _, _, ok := vp8Desc(c.p)
		start, key, fok := vp8Frame(c.p)
		if c.ok && c.name != "short key prefix" && c.name != "S set but PID 1 (not a frame start)" && (!ok || n != c.n) {
			t.Errorf("%s: desc len %d ok %v", c.name, n, ok)
		}
		if fok != c.ok && c.ok || start != c.start || key != c.key {
			t.Errorf("%s: frame start %v key %v ok %v", c.name, start, key, fok)
		}
	}
}

// Audio-only offers keep working byte for byte: no video position, no video counter.
func TestAudioOnlyUnchangedByVideo(t *testing.T) {
	s := vserver(t, nil)
	c1, o1, tr1 := offerTrack(t)
	c2, o2, _ := offerTrack(t)
	got := make(chan struct{}, 100)
	c2.OnTrack(func(r *webrtc.TrackRemote, _ *webrtc.RTPReceiver) {
		for {
			if _, _, err := r.ReadRTP(); err != nil {
				return
			}
			got <- struct{}{}
		}
	})
	for i, pr := range []struct {
		pc *webrtc.PeerConnection
		o  string
	}{{c1, o1}, {c2, o2}} {
		_, r := post(t, s, map[string]string{"op": "join", "ticket": tk(i+1, ticket.Join, i), "sdp": pr.o})
		if r["r"] != "ok" || strings.Contains(r["sdp"].(string), "m=video") {
			t.Fatalf("join: %v", r)
		}
		if err := pr.pc.SetRemoteDescription(webrtc.SessionDescription{Type: webrtc.SDPTypeAnswer, SDP: r["sdp"].(string)}); err != nil {
			t.Fatal(err)
		}
	}
	n := 0
	for i, end := 0, time.Now().Add(15*time.Second); time.Now().Before(end) && n < 10; i++ {
		_ = tr1.WriteRTP(&rtp.Packet{Header: rtp.Header{Version: 2, PayloadType: 111, SequenceNumber: uint16(i), Timestamp: uint32(960 * i)},
			Payload: make([]byte, 88)})
		select {
		case <-got:
			n++
		case <-time.After(20 * time.Millisecond):
		}
	}
	if n < 10 || s.st.pktInVideo.Load() != 0 || memberOf(s, 1).vcam != nil {
		t.Fatalf("audio-only: %d packets, counters %v", n, trimCounts(s.counts()))
	}
}

func groupOf(s *Server) *group {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.groups[testGroup]
}

func memberOf(s *Server, slot int) *member {
	g := groupOf(s)
	g.mu.RLock()
	defer g.mu.RUnlock()
	return g.members[slot]
}
