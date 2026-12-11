package main

// Video forwarding (docs/VIDEO-CALLS-PLAN.md 5.5, 6, 8.4; piece V5).
//
// A member's offer may carry video m-lines after its audio ones, in this fixed order: one sendonly (its camera), one
// sendonly (its screen share), N recvonly (camera positions, N = max-1) and one recvonly (the screen position).
// Camera packets of a member go to the camera position every other member gave it; the screen packets of the ONE
// current sharer of the group go to every other member's screen position. As with voice the payload (a sealed frame
// fragment the forwarder cannot read) is copied byte for byte and the RTP header is rebuilt per leg with no
// extension. The only thing read from a payload is the clear VP8 payload descriptor (RFC 7741) and, on the first
// packet of a frame, the first byte of the synthetic prefix (videocrypto.js): bit 0 == 0 says key frame. That is
// how a position switches source only at a key frame and how key frames are counted.
//
// RTCP on video legs is handled here, not by pion interceptors (the registry stays empty, so audio legs are
// untouched): NACKs from a receiver are answered from a ~1 s buffer of what this leg sent; gaps in a sender's
// stream are NACKed to it; PLI/FIR from a receiver go to the source's sender as a PLI (at most one per source
// stream per second). No header extension is negotiated on video either (no transport-wide-cc, no REMB).

import (
	"sort"
	"sync"
	"sync/atomic"
	"time"

	"github.com/pion/rtcp"
	"github.com/pion/rtp"
	"github.com/pion/webrtc/v4"
)

const (
	kindCam = 0
	kindScr = 1

	maxVideoPositions = 8 // video only in groups of up to 8 members
	vtsStep           = 3000
	ringSize          = 512
	ringMaxAge        = time.Second
	maxResendPerSec   = 200
	nackMaxGap        = 64
	screenIdle        = 3 * time.Second
)

// vp8Desc reads the VP8 payload descriptor (RFC 7741 4.2): its length, the S bit and PID. ok is false when the
// descriptor does not fit or no payload follows it.
func vp8Desc(p []byte) (n int, start bool, pid int, ok bool) {
	if len(p) < 1 {
		return
	}
	b := p[0]
	start, pid, n = b&0x10 != 0, int(b&7), 1
	if b&0x80 != 0 {
		if len(p) < 2 {
			return 0, false, 0, false
		}
		x := p[1]
		n = 2
		if x&0x80 != 0 { // I: PictureID, 7 or 15 bits
			if len(p) <= n {
				return 0, false, 0, false
			}
			if p[n]&0x80 != 0 {
				n++
			}
			n++
		}
		if x&0x40 != 0 { // L: TL0PICIDX
			n++
		}
		if x&0x30 != 0 { // T or K
			n++
		}
	}
	if n >= len(p) {
		return 0, false, 0, false
	}
	return n, start, pid, true
}

// vp8Frame: for a packet that starts a frame (S=1, PID=0), whether the synthetic prefix says key frame, and whether
// the prefix is whole (3 bytes, 10 on a key frame). Other packets: start=false.
func vp8Frame(p []byte) (start, key, ok bool) {
	n, s, pid, ok := vp8Desc(p)
	if !ok {
		return false, false, false
	}
	if !s || pid != 0 {
		return false, false, true
	}
	rest := p[n:]
	if p[n]&1 == 0 {
		return true, true, len(rest) >= 10
	}
	return true, false, len(rest) >= 3
}

// sentPkt: one packet this leg sent, for a NACK (the payload slice is shared by all legs and never changed).
type sentPkt struct {
	seq     uint16
	ts      uint32
	marker  bool
	payload []byte
	at      time.Time
}

// vposition: one outgoing video leg (a camera position or the screen position of a member).
type vposition struct {
	mu      sync.Mutex
	track   *webrtc.TrackLocalStaticRTP
	src     int // slot whose packets this position carries, -1 = none
	started bool
	waitKey bool // the source changed: nothing goes out until a key frame of the new source starts
	seqOff  uint16
	tsOff   uint32
	lastSeq uint16
	lastTs  uint32
	ring    [ringSize]sentPkt
	lose    func(seq uint16) bool // TESTS ONLY: a packet this says true for is not written (a loss on the way)
	rwin    time.Time
	rn      int
}

// forward one packet: written is the RTP bytes sent (0 = not sent); waiting says it was held for a key frame.
func (p *vposition) forward(src int, in *rtp.Packet, payload []byte, key bool, now time.Time) (written int, waiting bool) {
	p.mu.Lock()
	if p.src != src {
		p.src, p.waitKey = src, true
	}
	if p.waitKey {
		if !key {
			p.mu.Unlock()
			return 0, true
		}
		if p.started { // numbering runs on, so the receiver sees one stream
			p.seqOff = p.lastSeq + 1 - in.SequenceNumber
			p.tsOff = p.lastTs + vtsStep - in.Timestamp
		} else {
			p.seqOff, p.tsOff = 0, 0
		}
		p.waitKey = false
	}
	seq, ts := in.SequenceNumber+p.seqOff, in.Timestamp+p.tsOff
	if !p.started || int16(seq-p.lastSeq) > 0 { // a retransmission of an older packet does not move the clock back
		p.lastSeq, p.lastTs, p.started = seq, ts, true
	}
	p.ring[seq%ringSize] = sentPkt{seq: seq, ts: ts, marker: in.Marker, payload: payload, at: now}
	lose := p.lose != nil && p.lose(seq)
	p.mu.Unlock()
	if lose {
		return 12 + len(payload), false
	}
	out := &rtp.Packet{Header: rtp.Header{Version: 2, Marker: in.Marker, PayloadType: in.PayloadType, SequenceNumber: seq,
		Timestamp: ts, SSRC: in.SSRC}, Payload: payload}
	if err := p.track.WriteRTP(out); err != nil {
		return 0, false
	}
	return 12 + len(payload), false
}

// resend a packet this leg sent less than a second ago (at most maxResendPerSec a second per leg).
func (p *vposition) resend(seq uint16, now time.Time) (int, *rtp.Packet) {
	p.mu.Lock()
	e := p.ring[seq%ringSize]
	if e.payload == nil || e.seq != seq || now.Sub(e.at) > ringMaxAge {
		p.mu.Unlock()
		return 0, nil
	}
	if now.Sub(p.rwin) >= time.Second {
		p.rwin, p.rn = now, 0
	}
	if p.rn >= maxResendPerSec {
		p.mu.Unlock()
		return 0, nil
	}
	p.rn++
	p.mu.Unlock()
	out := &rtp.Packet{Header: rtp.Header{Version: 2, Marker: e.marker, SequenceNumber: e.seq, Timestamp: e.ts}, Payload: e.payload}
	if err := p.track.WriteRTP(out); err != nil {
		return 0, nil
	}
	return 12 + len(e.payload), out
}

// vsender: what the forwarder knows of one incoming video stream of a member.
type vsender struct {
	ssrc    atomic.Uint32
	lastPLI atomic.Int64 // unix nanoseconds
}

// bucket: byte and packet budgets of one incoming video stream (only its own read loop touches it).
type bucket struct {
	tokens, pkts  float64
	rateB, burstB float64
	rateP, burstP float64
	last          time.Time
}

func newBucket(bytesPerSec, pktsPerSec int) *bucket {
	return &bucket{tokens: float64(bytesPerSec), pkts: float64(pktsPerSec), rateB: float64(bytesPerSec),
		burstB: float64(bytesPerSec), rateP: float64(pktsPerSec), burstP: float64(pktsPerSec), last: time.Now()}
}

func (b *bucket) spend(n int, now time.Time) bool {
	dt := now.Sub(b.last).Seconds()
	b.last = now
	b.tokens = min(b.tokens+dt*b.rateB, b.burstB)
	b.pkts = min(b.pkts+dt*b.rateP, b.burstP)
	if b.tokens < float64(n) || b.pkts < 1 {
		return false
	}
	b.tokens -= float64(n)
	b.pkts--
	return true
}

// claimScreen: one screen sender per group, first come; it keeps the screen until it sends no screen packet for
// screenIdle. Slots are stored +1 so that the zero value means nobody.
func (g *group) claimScreen(slot int, now time.Time) bool {
	g.smu.Lock()
	defer g.smu.Unlock()
	if g.scrOwner != 0 && g.scrOwner != slot+1 && now.Sub(g.scrLast) < screenIdle {
		return false
	}
	g.scrOwner, g.scrLast = slot+1, now
	return true
}

func (g *group) releaseScreen(slot int) {
	g.smu.Lock()
	if g.scrOwner == slot+1 {
		g.scrOwner = 0
	}
	g.smu.Unlock()
}

func (g *group) screenOwner() int {
	g.smu.Lock()
	defer g.smu.Unlock()
	return g.scrOwner - 1
}

// freeVPos: the lowest camera position no source uses (g.mu held).
func (m *member) freeVPos() int {
	used := make([]bool, len(m.vcam))
	for _, i := range m.vassign {
		used[i] = true
	}
	for i := range used {
		if !used[i] {
			return i
		}
	}
	return -1
}

// requestKey: a PLI to the sender of this member's camera or screen stream, at most one per second per stream.
func (s *Server) requestKey(m *member, kind int) {
	v := &m.vs[kind]
	ssrc := v.ssrc.Load()
	if ssrc == 0 || m.gone.Load() {
		return
	}
	now := time.Now().UnixNano()
	last := v.lastPLI.Load()
	if last != 0 && now-last < int64(time.Second) {
		return
	}
	if !v.lastPLI.CompareAndSwap(last, now) {
		return
	}
	s.st.pli.Add(1)
	_ = m.pc.WriteRTCP([]rtcp.Packet{&rtcp.PictureLossIndication{MediaSSRC: ssrc}})
}

// requestKeysFor: a member just connected: every video sender of the group gets a PLI, so that the newcomer's
// positions can start within about a second.
func (s *Server) requestKeysFor(m *member) {
	g := m.g
	g.mu.RLock()
	var others []*member
	for _, o := range g.members {
		if o != m && o.vcam != nil {
			others = append(others, o)
		}
	}
	g.mu.RUnlock()
	owner := g.screenOwner()
	for _, o := range others {
		s.requestKey(o, kindCam)
		if o.slot == owner {
			s.requestKey(o, kindScr)
		}
	}
}

// keyForPosition: a receiver asked for a key frame on this position: the source's sender gets a PLI.
func (s *Server) keyForPosition(m *member, p *vposition, kind int) {
	p.mu.Lock()
	src := p.src
	p.mu.Unlock()
	if src < 0 {
		return
	}
	g := m.g
	g.mu.RLock()
	o := g.members[src]
	g.mu.RUnlock()
	if o != nil {
		s.st.pliIn.Add(1)
		s.requestKey(o, kind)
	}
}

// positionRTCP: what a receiver tells the forwarder about one video leg: NACK, PLI, FIR (reports and the rest are
// read and ignored).
func (s *Server) positionRTCP(m *member, snd *webrtc.RTPSender, p *vposition, kind int) {
	for {
		pkts, _, err := snd.ReadRTCP()
		if err != nil {
			return
		}
		for _, pk := range pkts {
			switch x := pk.(type) {
			case *rtcp.TransportLayerNack:
				s.st.nack.Add(1)
				now := time.Now()
				for _, pr := range x.Nacks {
					pr.Range(func(seq uint16) bool {
						if w, out := p.resend(seq, now); w > 0 {
							s.st.resent.Add(1)
							s.st.bytesOutVideo.Add(int64(w))
							s.vbytes.Add(int64(w + packetOverhead))
							if s.capt != nil {
								s.captureVideo(out, "out")
							}
						}
						return true
					})
				}
			case *rtcp.PictureLossIndication, *rtcp.FullIntraRequest:
				s.keyForPosition(m, p, kind)
			}
		}
	}
}

// videoCapOK: the forwarder's video bytes out in the current second are below --video-out-mbps. Voice never asks.
func (s *Server) videoCapOK() bool {
	if s.cfg.videoOutBytes <= 0 {
		return true
	}
	now := time.Now().UnixNano()
	st := s.vwin.Load()
	if now-st >= int64(time.Second) && s.vwin.CompareAndSwap(st, now) {
		s.vbytes.Store(0)
	}
	return s.vbytes.Load() < s.cfg.videoOutBytes
}

// videoLoop: one member's camera or screen stream, packet by packet, to the position each other member gave it.
func (s *Server) videoLoop(m *member, tr *webrtc.TrackRemote, kind int) {
	buf := make([]byte, 1500)
	var pkt rtp.Packet
	rate := s.cfg.camBytes
	if kind == kindScr {
		rate = s.cfg.scrBytes
	}
	b := newBucket(rate, s.cfg.videoPPS)
	nk := &nackGen{miss: map[uint16]*missInfo{}}
	for {
		n, _, err := tr.Read(buf)
		if err != nil || m.gone.Load() {
			return
		}
		if err := pkt.Unmarshal(buf[:n]); err != nil {
			continue
		}
		now := time.Now()
		s.st.pktInVideo.Add(1)
		s.st.bytesInVideo.Add(int64(n))
		if pkt.Header.Extension {
			s.st.extIn.Add(1)
		}
		if s.capt != nil {
			s.captureVideo(&pkt, "in")
		}
		if len(pkt.Payload) < 1 || len(pkt.Payload) > s.cfg.maxVideo {
			s.st.dropSize.Add(1)
			continue
		}
		start, key, ok := vp8Frame(pkt.Payload)
		if !ok {
			s.st.dropDesc.Add(1)
			continue
		}
		g := m.g
		if kind == kindScr && !g.claimScreen(m.slot, now) {
			s.st.dropBusy.Add(1)
			continue
		}
		if !b.spend(n+packetOverhead, now) {
			s.st.dropRate.Add(1)
			continue
		}
		if !s.videoCapOK() {
			s.st.dropVideoCap.Add(1)
			continue
		}
		s.nackGen(m, kind, nk, pkt.SequenceNumber, now) // (after the budget: a sender's own gaps cost its budget first)
		if start && key {
			s.st.keyFrames.Add(1)
		}
		payload := append([]byte(nil), pkt.Payload...) // one copy shared by every leg and its NACK buffer
		waited := false
		g.mu.RLock()
		for _, o := range g.members {
			if o == m {
				continue
			}
			var p *vposition
			if kind == kindScr {
				p = o.vscr
			} else if i, ok := o.vassign[m.slot]; ok {
				p = o.vcam[i]
			}
			if p == nil {
				if o.vcam != nil {
					s.st.dropNoPos.Add(1)
				}
				continue
			}
			w, wait := p.forward(m.slot, &pkt, payload, start && key, now)
			switch {
			case w > 0:
				s.st.pktOutVideo.Add(1)
				s.st.bytesOutVideo.Add(int64(w))
				s.vbytes.Add(int64(w + packetOverhead))
				if s.capt != nil {
					s.captureVideo(&rtp.Packet{Header: rtp.Header{Version: 2, Marker: pkt.Marker}, Payload: payload}, "out")
				}
			case wait:
				waited = true
			default:
				s.st.dropWrite.Add(1)
			}
		}
		g.mu.RUnlock()
		if waited { // some position waits for a key frame of this stream
			s.requestKey(m, kind)
		}
	}
}

// ---- NACKs towards a sender ---------------------------------------------------------------------------------

type missInfo struct {
	first, asked time.Time
	tries        int
}

type nackGen struct {
	init     bool
	last     uint16
	miss     map[uint16]*missInfo
	lastSend time.Time
}

// nackGen follows one incoming stream's sequence numbers; a gap is asked for again (up to 3 times, 60 ms apart)
// and given up after half a second. A gap too big for a NACK asks for a key frame instead.
func (s *Server) nackGen(m *member, kind int, nk *nackGen, seq uint16, now time.Time) {
	if !nk.init {
		nk.init, nk.last = true, seq
		return
	}
	switch d := int16(seq - nk.last); {
	case d > 1:
		if d > nackMaxGap {
			clear(nk.miss)
			s.requestKey(m, kind)
		} else {
			for x := nk.last + 1; x != seq; x++ {
				nk.miss[x] = &missInfo{first: now}
			}
		}
		nk.last = seq
	case d == 1:
		nk.last = seq
	case d < 0:
		delete(nk.miss, seq)
	}
	if len(nk.miss) == 0 || now.Sub(nk.lastSend) < 20*time.Millisecond {
		return
	}
	var due []uint16
	for x, mi := range nk.miss {
		if now.Sub(mi.first) > 500*time.Millisecond || mi.tries >= 3 {
			delete(nk.miss, x)
		} else if mi.tries == 0 || now.Sub(mi.asked) >= 60*time.Millisecond {
			mi.tries++
			mi.asked = now
			due = append(due, x)
		}
	}
	if len(due) == 0 {
		return
	}
	nk.lastSend = now
	ssrc := m.vs[kind].ssrc.Load()
	s.st.nackOut.Add(1)
	_ = m.pc.WriteRTCP([]rtcp.Packet{&rtcp.TransportLayerNack{MediaSSRC: ssrc, Nacks: nackPairs(due)}})
}

// nackPairs: sequence numbers as RTCP NACK pairs (a base and a bit mask of the next 16).
func nackPairs(seqs []uint16) []rtcp.NackPair {
	sort.Slice(seqs, func(i, j int) bool { return int16(seqs[i]-seqs[j]) < 0 })
	var out []rtcp.NackPair
	for i := 0; i < len(seqs); {
		pr := rtcp.NackPair{PacketID: seqs[i]}
		j := i + 1
		for ; j < len(seqs) && int16(seqs[j]-seqs[i]) <= 16; j++ {
			pr.LostPackets |= 1 << (seqs[j] - seqs[i] - 1)
		}
		out = append(out, pr)
		i = j
	}
	return out
}
