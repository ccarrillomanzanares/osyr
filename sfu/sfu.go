package main

// The forwarder: groups, members, positions and the forwarding of sealed frames (docs/GROUP-CALLS-PLAN.md 4.2, 7.6).
//
// Each member has ONE PeerConnection to the forwarder. The member's offer has one sendonly audio m-line (its own
// voice) and up to max-1 recvonly audio m-lines ("positions"). The forwarder answers with one RTP track per position
// and gives each other member of the group one position of this member. Positions are fixed for the life of the
// connection, so a join or a leave never needs a renegotiation: a position just starts or stops carrying packets.
// The receiver opens every frame by its SFrame key id (slot, epoch), never by which position it came on.
//
// What the forwarder does to a packet: SRTP is opened (it terminates DTLS-SRTP per leg), the RTP header is
// rebuilt for the leg (SSRC, payload type, a sequence number and timestamp that run on when a position changes
// source) WITHOUT any header extension, CSRC or padding, and the payload, the sealed frame it cannot read, is
// copied byte for byte. No extension is negotiated (none is registered in the media engine), so no audio level
// ever travels, and none a sender adds anyway is passed on. No decoding, no mixing, no "who is talking".
//
// Video (video.go, V5): an offer may add video m-lines after the audio ones (camera, screen, max-1 camera positions,
// one screen position; VP8; groups of up to 8). Camera packets go to each other member's camera position for that
// source, the screen packets of the one current sharer to every screen position, payload byte for byte, header
// rebuilt without extension. The forwarder reads only the clear VP8 descriptor and the first byte of the synthetic
// prefix (key frame or not). Voice paths do not touch any of it.

import (
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/netip"
	"os"
	"sync"
	"sync/atomic"
	"time"

	"github.com/pion/rtp"
	"github.com/pion/sdp/v3"
	"github.com/pion/webrtc/v4"
	"osyr.org/sfu/internal/ticket"
)

// Answers to the HTTP layer.
var (
	errGone  = errors.New("gone")  // bad or expired ticket, kicked slot, ended group: one answer for all
	errLimit = errors.New("limit") // a limit of this server
	errBad   = errors.New("bad")   // a malformed offer
)

type stats struct {
	joins, refused, kicks, closed                   atomic.Int64
	pktIn, bytesIn, pktOut, bytesOut                atomic.Int64
	dropSize, dropRate, dropNoPos, dropWrite, extIn atomic.Int64
	reused, joinRate, pairSwitch, leaseOut          atomic.Int64
	// video (video.go)
	pktInVideo, bytesInVideo, pktOutVideo, bytesOutVideo atomic.Int64
	keyFrames, pli, pliIn, nack, nackOut, resent         atomic.Int64
	dropBusy, dropVideoCap, dropDesc                     atomic.Int64
}

type position struct {
	mu      sync.Mutex
	track   *webrtc.TrackLocalStaticRTP
	src     int // slot whose packets this position carries now, -1 = none
	started bool
	seqOff  uint16
	tsOff   uint32
	lastSeq uint16
	lastTs  uint32
}

type member struct {
	g         *group
	slot      int
	pc        *webrtc.PeerConnection
	pos       []*position
	assign    map[int]int // source slot -> index in pos (g.mu)
	connected atomic.Bool
	gone      atomic.Bool
	lease     atomic.Int64 // unix nanoseconds: the leg goes unless the call server renews it before (review G6.4)
	// the timers of this leg (never connected, longest life), stopped by leave: no goroutine sleeps for hours
	tmu     sync.Mutex
	timers  []*time.Timer
	stopped bool
	// consent (consent.go): the leg's socket, its check credentials, the selected address, the end of the leg
	cc       *consentConn
	user     string // "<member's ufrag>:<forwarder's ufrag>"
	pwd      string // the member's ICE password
	pairCh   chan netip.AddrPort
	done     chan struct{}
	doneOnce sync.Once
	// the remote address of the selected ICE pair, when the first was selected, changes since (ICE agent only)
	firstAddr netip.AddrPort
	firstAt   time.Time
	switches  int
	// the sender's budgets, touched only by its own read loop: bytes (with each packet's overhead) and packets
	tokens, pkts float64
	last         time.Time
	// video (video.go): offered video m-lines make vcam non-nil
	vcam    []*vposition                // camera positions, one per other member at most
	vscr    *vposition                  // the screen position
	vassign map[int]int                 // source slot -> index in vcam (g.mu)
	vs      [2]vsender                  // this member's own camera and screen streams
	vrecv   map[*webrtc.RTPReceiver]int // incoming video receiver -> kindCam / kindScr (read only after the join)
}

type group struct {
	id      string
	max     int
	pending int // joins under way (Server.mu): the group is not forgotten meanwhile
	mu      sync.RWMutex
	members map[int]*member
	// the one screen sender (video.go): slot+1, 0 = nobody, and when it last sent a screen packet
	smu      sync.Mutex
	scrOwner int
	scrLast  time.Time
}

// Server is the whole forwarder state, RAM only.
type Server struct {
	cfg    config
	apis   []*webrtc.API  // one per muxed UDP port
	conns  []*consentConn // the socket of each (consent.go)
	next   atomic.Uint64
	mu     sync.Mutex
	groups map[string]*group
	peers  int
	banned map[string]time.Time // "group" or "group/slot" -> until (kicked slots, ended groups)
	used   map[string]int64     // MAC of a join ticket already used -> its expiry (unix s): a ticket joins once
	win    map[string]*window   // joins per slot ("group/slot") and per group ("group") in the current minute
	st     stats
	vwin   atomic.Int64 // video bytes out in the current second: when it started (unix ns) and the bytes
	vbytes atomic.Int64
	capt   chan []byte
}

func newServer(cfg config, apis []*webrtc.API, conns []*consentConn) *Server {
	s := &Server{cfg: cfg, apis: apis, conns: conns, groups: map[string]*group{}, banned: map[string]time.Time{},
		used: map[string]int64{}, win: map[string]*window{}}
	if cfg.capture != "" {
		s.capt = make(chan []byte, 4096)
		go s.captureLoop(cfg.capture)
	}
	return s
}

// join: a member's offer in, the forwarder's answer out (every candidate in it: no trickle).
func (s *Server) join(t ticket.Ticket, offer string) (string, error) {
	if t.Kind != ticket.Join || t.Max > s.cfg.maxMembers {
		return "", errGone
	}
	if s.isBanned(t) {
		return "", errGone
	}
	if len(offer) > 32*1024 {
		return "", errBad
	}
	var parsed sdp.SessionDescription
	if err := parsed.UnmarshalString(offer); err != nil {
		return "", errBad
	}
	sendM, recvM := 0, 0
	var vids []string // directions of the video m-lines, in order
	for _, md := range parsed.MediaDescriptions {
		switch md.MediaName.Media {
		case "audio":
			if len(vids) > 0 {
				return "", errBad // audio first, then video
			}
			switch {
			case hasAttr(md, "sendonly"):
				sendM++
			case hasAttr(md, "recvonly"):
				recvM++
			default:
				return "", errBad
			}
		case "video":
			switch {
			case hasAttr(md, "sendonly"):
				vids = append(vids, "sendonly")
			case hasAttr(md, "recvonly"):
				vids = append(vids, "recvonly")
			default:
				return "", errBad
			}
		default:
			return "", errBad // audio and video only: no data channel
		}
	}
	if sendM != 1 || recvM < 1 || recvM > t.Max-1 {
		return "", errBad
	}
	vcamN := 0
	if len(vids) > 0 { // camera, screen, max-1 camera positions, one screen position (video only in groups of up to 8)
		if t.Max > maxVideoPositions {
			return "", errBad
		}
		vcamN = t.Max - 1
		if len(vids) != vcamN+3 || vids[0] != "sendonly" || vids[1] != "sendonly" {
			return "", errBad
		}
		for _, d := range vids[2:] {
			if d != "recvonly" {
				return "", errBad
			}
		}
	}
	if err := s.admit(t); err != nil { // after the offer's checks: a malformed offer does not burn the ticket
		return "", err
	}

	s.mu.Lock()
	g := s.groups[t.Group]
	if g == nil {
		if len(s.groups) >= s.cfg.maxGroups {
			s.mu.Unlock()
			return "", errLimit
		}
		g = &group{id: t.Group, max: t.Max, members: map[int]*member{}}
		s.groups[t.Group] = g
	}
	if g.max != t.Max || s.peers >= s.cfg.maxPeers {
		s.mu.Unlock()
		s.dropGroupIfEmpty(g)
		return "", errLimit
	}
	if len(s.banned) > 100000 { // a flood of kicks cannot grow the map without end
		s.mu.Unlock()
		return "", errLimit
	}
	s.peers++ // reserved now, so parallel joins cannot pass the limit
	g.pending++
	s.mu.Unlock()
	defer func() {
		s.mu.Lock()
		g.pending--
		s.mu.Unlock()
		s.dropGroupIfEmpty(g)
	}()

	m, answer, err := s.newMember(g, t.Slot, offer, vcamN)
	if err != nil {
		s.mu.Lock()
		s.peers--
		s.mu.Unlock()
		return "", err
	}

	g.mu.Lock()
	old := g.members[t.Slot]
	if old != nil { // the same member connecting again (a new page load, a network change): the old leg goes
		g.mu.Unlock()
		s.leave(old)
		g.mu.Lock()
	}
	if len(g.members) >= g.max {
		g.mu.Unlock()
		m.gone.Store(true)
		m.stop()
		_ = m.pc.Close()
		s.mu.Lock()
		s.peers--
		s.mu.Unlock()
		return "", errLimit
	}
	for _, o := range g.members {
		if i := o.freePos(); i >= 0 {
			o.assign[m.slot] = i
		}
		if i := m.freePos(); i >= 0 {
			m.assign[o.slot] = i
		}
		if o.vcam != nil && m.vcam != nil { // video positions, in both directions
			if i := o.freeVPos(); i >= 0 {
				o.vassign[m.slot] = i
			}
			if i := m.freeVPos(); i >= 0 {
				m.vassign[o.slot] = i
			}
		}
	}
	g.members[m.slot] = m
	g.mu.Unlock()
	s.st.joins.Add(1)
	if s.isBanned(t) { // kicked while this join was under way
		s.leave(m)
		return "", errGone
	}

	// a leg that never connects, or outlives the longest call, goes; timers, stopped by leave (review G6.2)
	m.after(s.cfg.connectTimeout, func() {
		if !m.connected.Load() {
			s.leave(m)
		}
	})
	m.after(s.cfg.maxLife, func() { s.leave(m) })
	return answer, nil
}

// after runs f once d has passed, unless the leg has left by then.
func (m *member) after(d time.Duration, f func()) {
	m.tmu.Lock()
	defer m.tmu.Unlock()
	if !m.stopped {
		m.timers = append(m.timers, time.AfterFunc(d, f))
	}
}

func (m *member) stopTimers() {
	m.tmu.Lock()
	m.stopped = true
	for _, t := range m.timers {
		t.Stop()
	}
	m.timers = nil
	m.tmu.Unlock()
}

type window struct {
	start time.Time
	n     int
}

// Joins per minute: a slot joins again after a network change or a page load, a few times at most; a group's
// members all join at its start and when it moves to the forwarder (review G6.2).
const (
	joinsPerSlot   = 6
	joinsPerMember = 4 // a group: this many per member of its max in a minute
	maxUsed        = 200000
)

// admit: a join ticket is used once (remembered by its MAC until it expires: a copied ticket cannot join again),
// and joins are counted per slot and per group in one-minute windows.
func (s *Server) admit(t ticket.Ticket) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := s.used[t.MAC]; ok {
		s.st.reused.Add(1)
		return errGone
	}
	if len(s.used) >= maxUsed || len(s.win) >= maxUsed {
		return errLimit
	}
	now := time.Now()
	slotKey := fmt.Sprintf("%s/%d", t.Group, t.Slot)
	for _, c := range []struct {
		key string
		max int
	}{{slotKey, joinsPerSlot}, {t.Group, joinsPerMember * t.Max}} {
		w := s.win[c.key]
		if w != nil && now.Sub(w.start) < time.Minute && w.n >= c.max {
			s.st.joinRate.Add(1)
			return errLimit
		}
	}
	for _, k := range []string{slotKey, t.Group} {
		w := s.win[k]
		if w == nil || now.Sub(w.start) >= time.Minute {
			w = &window{start: now}
			s.win[k] = w
		}
		w.n++
	}
	s.used[t.MAC] = t.Exp
	return nil
}

func (s *Server) isBanned(t ticket.Ticket) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	now := time.Now()
	for _, k := range []string{t.Group, fmt.Sprintf("%s/%d", t.Group, t.Slot)} {
		if until, ok := s.banned[k]; ok && now.Before(until) {
			return true
		}
	}
	return false
}

func hasAttr(md *sdp.MediaDescription, k string) bool {
	_, ok := md.Attribute(k)
	return ok
}

// freePos: the lowest position no source uses (g.mu held).
func (m *member) freePos() int {
	used := make([]bool, len(m.pos))
	for _, i := range m.assign {
		used[i] = true
	}
	for i := range used {
		if !used[i] {
			return i
		}
	}
	return -1
}

func (s *Server) newMember(g *group, slot int, offer string, vcamN int) (*member, string, error) {
	// connections are spread over the muxed ports: one socket's send lock caps at ~40k packets/s (plan 7.6)
	idx := int(s.next.Add(1) % uint64(len(s.apis)))
	api := s.apis[idx]
	pc, err := api.NewPeerConnection(webrtc.Configuration{})
	if err != nil {
		return nil, "", errLimit
	}
	m := &member{g: g, slot: slot, pc: pc, assign: map[int]int{}, vassign: map[int]int{}, tokens: float64(s.cfg.burstBytes),
		pkts: float64(s.cfg.burstPkts), last: time.Now(), pairCh: make(chan netip.AddrPort, 1), done: make(chan struct{})}
	if idx < len(s.conns) {
		m.cc = s.conns[idx]
	}
	m.lease.Store(time.Now().Add(s.cfg.lease).UnixNano())
	// gone first: closing fires the state handler, whose leave must not count this leg out of s.peers again (the
	// join that called us does that, review G6.6)
	fail := func(e error) (*member, string, error) {
		m.gone.Store(true)
		m.stop()
		_ = pc.Close()
		return nil, "", e
	}
	if err := pc.SetRemoteDescription(webrtc.SessionDescription{Type: webrtc.SDPTypeOffer, SDP: offer}); err != nil {
		return fail(errBad)
	}
	for _, tr := range pc.GetTransceivers() {
		if tr.Direction() != webrtc.RTPTransceiverDirectionSendonly || tr.Sender() != nil {
			continue
		}
		if tr.Kind() == webrtc.RTPCodecTypeVideo {
			id := "vs"
			if len(m.vcam) < vcamN {
				id = fmt.Sprintf("vc%d", len(m.vcam))
			} else if m.vscr != nil {
				return fail(errBad)
			}
			tk, err := webrtc.NewTrackLocalStaticRTP(webrtc.RTPCodecCapability{MimeType: webrtc.MimeTypeVP8, ClockRate: 90000}, id, "osyr")
			if err != nil {
				return fail(errLimit)
			}
			snd, err := pc.AddTrack(tk)
			if err != nil {
				return fail(errBad)
			}
			vp := &vposition{track: tk, src: -1}
			kind := kindCam
			if id == "vs" {
				m.vscr, kind = vp, kindScr
			} else {
				m.vcam = append(m.vcam, vp)
			}
			go s.positionRTCP(m, snd, vp, kind)
			continue
		}
		tk, err := webrtc.NewTrackLocalStaticRTP(webrtc.RTPCodecCapability{MimeType: webrtc.MimeTypeOpus, ClockRate: 48000, Channels: 2},
			fmt.Sprintf("p%d", len(m.pos)), "osyr")
		if err != nil {
			return fail(errLimit)
		}
		snd, err := pc.AddTrack(tk)
		if err != nil {
			return fail(errBad)
		}
		go drainRTCP(snd)
		m.pos = append(m.pos, &position{track: tk, src: -1})
	}
	if len(m.pos) == 0 {
		return fail(errBad)
	}
	if vcamN > 0 {
		if len(m.vcam) != vcamN || m.vscr == nil {
			return fail(errBad)
		}
		m.vrecv = map[*webrtc.RTPReceiver]int{}
		for _, tr := range pc.GetTransceivers() {
			if tr.Kind() == webrtc.RTPCodecTypeVideo && tr.Direction() == webrtc.RTPTransceiverDirectionRecvonly {
				m.vrecv[tr.Receiver()] = len(m.vrecv) // the first is the camera, the second the screen
			}
		}
		if len(m.vrecv) != 2 {
			return fail(errBad)
		}
	}
	ans, err := pc.CreateAnswer(nil)
	if err != nil {
		return fail(errBad)
	}
	done := webrtc.GatheringCompletePromise(pc)
	if err := pc.SetLocalDescription(ans); err != nil {
		return fail(errBad)
	}
	select {
	case <-done:
	case <-time.After(s.cfg.gatherTimeout):
		return fail(errLimit)
	}
	// the handlers last, when nothing above can fail any more (the member sends no check before it has the answer)
	pc.OnTrack(func(tr *webrtc.TrackRemote, rc *webrtc.RTPReceiver) {
		go drainReceiverRTCP(rc)
		if tr.Kind() == webrtc.RTPCodecTypeVideo {
			if kind, ok := m.vrecv[rc]; ok && kind <= kindScr {
				m.vs[kind].ssrc.Store(uint32(tr.SSRC()))
				s.videoLoop(m, tr, kind)
			}
			return
		}
		s.readLoop(m, tr)
	})
	pc.OnConnectionStateChange(func(st webrtc.PeerConnectionState) {
		switch st {
		case webrtc.PeerConnectionStateConnected:
			if !m.connected.Swap(true) && m.vcam != nil {
				s.requestKeysFor(m)
			}
		case webrtc.PeerConnectionStateFailed, webrtc.PeerConnectionStateClosed:
			s.leave(m)
		}
	})
	if snd := pc.GetSenders(); len(snd) > 0 && snd[0].Transport() != nil {
		snd[0].Transport().ICETransport().OnSelectedCandidatePairChange(func(p *webrtc.ICECandidatePair) {
			if p == nil || p.Remote == nil {
				return
			}
			if ip, err := netip.ParseAddr(p.Remote.Address); err == nil {
				s.onPair(m, netip.AddrPortFrom(ip.Unmap(), p.Remote.Port))
			}
		})
	}
	ru, rp := iceCreds(offer)
	lu, _ := iceCreds(pc.LocalDescription().SDP)
	if ru == "" || rp == "" || lu == "" {
		return fail(errBad)
	}
	m.user, m.pwd = ru+":"+lu, rp
	if m.cc != nil {
		go s.consentLoop(m)
	}
	return m, pc.LocalDescription().SDP, nil
}

// iceCreds: the ICE ufrag and password of an SDP (session level or the first media section that has them).
func iceCreds(sdpText string) (string, string) {
	var d sdp.SessionDescription
	if d.UnmarshalString(sdpText) != nil {
		return "", ""
	}
	u, _ := d.Attribute("ice-ufrag")
	p, _ := d.Attribute("ice-pwd")
	for _, md := range d.MediaDescriptions {
		if u == "" {
			u, _ = md.Attribute("ice-ufrag")
		}
		if p == "" {
			p, _ = md.Attribute("ice-pwd")
		}
	}
	return u, p
}

// stop ends the leg's timers and its consent loop (once).
func (m *member) stop() {
	m.stopTimers()
	m.doneOnce.Do(func() {
		if m.done != nil {
			close(m.done)
		}
	})
}

// onPair: an ICE-lite agent switches to whatever pair a check with a valid MESSAGE-INTEGRITY nominates, and the
// media follow it. Whoever saw one binding request could replay it later from (or spoof it as) another address and
// turn the leg into a stream towards a third party. A browser settles its pair in the first moments (it checks from
// each of its addresses and may nominate a better pair once that one answers: seen in the page tests), and a member
// whose network changes joins again with a new ticket. So the pair may change only within pairSettle of the first
// selection, at most pairSwitches times; any later change of the remote address closes the leg (review G6.1).
//
// Within that window a member could still forge its source as a third party; consent (consent.go) covers it: no
// media go to an address until it has answered the forwarder's own check, and they stop once it no longer does.
// An address another live leg holds is refused (the consent gate is per address).
func (s *Server) onPair(m *member, remote netip.AddrPort) {
	now := time.Now()
	switch {
	case !m.firstAddr.IsValid():
		m.firstAddr, m.firstAt = remote, now
	case remote == m.firstAddr:
		return
	case now.Sub(m.firstAt) < pairSettle && m.switches < pairSwitches:
		m.firstAddr = remote
		m.switches++
	default:
		s.st.pairSwitch.Add(1)
		s.leave(m)
		return
	}
	if m.cc == nil {
		return
	}
	if !m.cc.claim(remote, m) {
		s.st.pairSwitch.Add(1)
		s.leave(m)
		return
	}
	select { // the newest address replaces one not yet taken by the loop
	case <-m.pairCh:
	default:
	}
	m.pairCh <- remote
}

const (
	pairSettle   = 10 * time.Second
	pairSwitches = 4
)

func drainRTCP(snd *webrtc.RTPSender) {
	b := make([]byte, 1500)
	for {
		if _, _, err := snd.Read(b); err != nil {
			return
		}
	}
}

func drainReceiverRTCP(rc *webrtc.RTPReceiver) {
	b := make([]byte, 1500)
	for {
		if _, _, err := rc.Read(b); err != nil {
			return
		}
	}
}

// leave takes a member out: its positions in the others are freed, its connection closed.
func (s *Server) leave(m *member) {
	if m.gone.Swap(true) {
		return
	}
	m.stop()
	g := m.g
	g.mu.Lock()
	if g.members[m.slot] == m {
		delete(g.members, m.slot)
		g.releaseScreen(m.slot)
		for _, o := range g.members {
			if i, ok := o.assign[m.slot]; ok {
				delete(o.assign, m.slot)
				p := o.pos[i]
				p.mu.Lock()
				p.src = -1
				p.mu.Unlock()
			}
			if i, ok := o.vassign[m.slot]; ok {
				delete(o.vassign, m.slot)
				p := o.vcam[i]
				p.mu.Lock()
				p.src = -1
				p.mu.Unlock()
			}
			if o.vscr != nil {
				o.vscr.mu.Lock()
				if o.vscr.src == m.slot {
					o.vscr.src = -1
				}
				o.vscr.mu.Unlock()
			}
		}
	}
	g.mu.Unlock()
	s.mu.Lock()
	s.peers--
	s.mu.Unlock()
	s.st.closed.Add(1)
	go m.pc.Close()
	s.dropGroupIfEmpty(g)
}

func (s *Server) dropGroupIfEmpty(g *group) {
	s.mu.Lock()
	defer s.mu.Unlock()
	g.mu.RLock()
	empty := len(g.members) == 0
	g.mu.RUnlock()
	if empty && g.pending == 0 && s.groups[g.id] == g {
		delete(s.groups, g.id)
	}
}

// kick: the call server says a slot was removed or left (kind k), or the group ended (kind e).
func (s *Server) kick(t ticket.Ticket) {
	s.st.kicks.Add(1)
	until := time.Now().Add(ticket.MaxTTL * time.Second) // outlives every join ticket issued before it
	s.mu.Lock()
	key := t.Group
	if t.Kind == ticket.Kick {
		key = fmt.Sprintf("%s/%d", t.Group, t.Slot)
	}
	s.banned[key] = until
	g := s.groups[t.Group]
	s.mu.Unlock()
	if g == nil {
		return
	}
	var out []*member
	g.mu.RLock()
	for sl, m := range g.members {
		if t.Kind == ticket.End || sl == t.Slot {
			out = append(out, m)
		}
	}
	g.mu.RUnlock()
	for _, m := range out {
		s.leave(m)
	}
}

func (s *Server) purgeBans() {
	s.mu.Lock()
	now := time.Now()
	for k, u := range s.banned {
		if now.After(u) {
			delete(s.banned, k)
		}
	}
	for k, exp := range s.used {
		if exp < now.Unix() {
			delete(s.used, k)
		}
	}
	for k, w := range s.win {
		if now.Sub(w.start) >= time.Minute {
			delete(s.win, k)
		}
	}
	s.mu.Unlock()
}

// readLoop: one member's voice, packet by packet, to the position each other member gave it.
func (s *Server) readLoop(m *member, tr *webrtc.TrackRemote) {
	buf := make([]byte, 1500)
	var pkt rtp.Packet
	for {
		n, _, err := tr.Read(buf)
		if err != nil || m.gone.Load() {
			return
		}
		if err := pkt.Unmarshal(buf[:n]); err != nil {
			continue
		}
		s.st.pktIn.Add(1)
		s.st.bytesIn.Add(int64(n))
		if pkt.Header.Extension {
			s.st.extIn.Add(1)
		}
		if s.capt != nil {
			s.capture(&pkt)
		}
		if !s.cfg.payloadOK(len(pkt.Payload)) {
			s.st.dropSize.Add(1)
			continue
		}
		if !m.spend(n+packetOverhead, &s.cfg) {
			s.st.dropRate.Add(1)
			continue
		}
		g := m.g
		g.mu.RLock()
		for _, o := range g.members {
			if o == m {
				continue
			}
			i, ok := o.assign[m.slot]
			if !ok {
				s.st.dropNoPos.Add(1)
				continue
			}
			if w := o.pos[i].forward(m.slot, &pkt); w > 0 {
				s.st.pktOut.Add(1)
				s.st.bytesOut.Add(int64(w))
			} else {
				s.st.dropWrite.Add(1)
			}
		}
		g.mu.RUnlock()
	}
}

// payloadOK: only a sealed voice frame's size is forwarded (84-91 bytes as the members build them, plan 7.6).
func (c *config) payloadOK(n int) bool { return n >= c.minPayload && n <= c.maxPayload }

// packetOverhead: what one packet costs on the wire besides its RTP bytes (IPv4 20 + UDP 8 + SRTP tag 16), so
// that many tiny packets cannot pass a byte budget made for voice (review G6.3).
const packetOverhead = 44

// spend: two token buckets, bytes and packets per second (each sender's own; only its read loop touches them).
func (m *member) spend(n int, c *config) bool {
	now := time.Now()
	dt := now.Sub(m.last).Seconds()
	m.last = now
	m.tokens = min(m.tokens+dt*float64(c.rateBytes), float64(c.burstBytes))
	m.pkts = min(m.pkts+dt*float64(c.ratePkts), float64(c.burstPkts))
	if m.tokens < float64(n) || m.pkts < 1 {
		return false
	}
	m.tokens -= float64(n)
	m.pkts--
	return true
}

// renew: the call server's lease round (op renew): each ticket of kind r keeps that slot's leg for one more lease.
func (s *Server) renew(t ticket.Ticket) {
	s.mu.Lock()
	g := s.groups[t.Group]
	s.mu.Unlock()
	if g == nil {
		return
	}
	g.mu.RLock()
	if m := g.members[t.Slot]; m != nil {
		m.lease.Store(time.Now().Add(s.cfg.lease).UnixNano())
	}
	g.mu.RUnlock()
}

// expireLeases: a leg the call server stopped renewing goes (a kick lost while either server restarted, review G6.4).
func (s *Server) expireLeases() {
	now := time.Now().UnixNano()
	s.mu.Lock()
	gs := make([]*group, 0, len(s.groups))
	for _, g := range s.groups {
		gs = append(gs, g)
	}
	s.mu.Unlock()
	var out []*member
	for _, g := range gs {
		g.mu.RLock()
		for _, m := range g.members {
			if m.lease.Load() < now {
				out = append(out, m)
			}
		}
		g.mu.RUnlock()
	}
	for _, m := range out {
		s.st.leaseOut.Add(1)
		s.leave(m)
	}
}

// forward one packet on this position: a fresh header (no extension, CSRC or padding), the payload unchanged.
// Returns the bytes written (0 = not written).
func (p *position) forward(src int, in *rtp.Packet) int {
	p.mu.Lock()
	if p.src != src {
		if p.started { // the position changes source: numbering runs on, so the receiver sees one stream
			p.seqOff = p.lastSeq + 1 - in.SequenceNumber
			p.tsOff = p.lastTs + 960 - in.Timestamp
		} else {
			p.seqOff, p.tsOff = 0, 0
		}
		p.src = src
	}
	h := rtp.Header{
		Version:        2,
		Marker:         in.Marker,
		PayloadType:    in.PayloadType,
		SequenceNumber: in.SequenceNumber + p.seqOff,
		Timestamp:      in.Timestamp + p.tsOff,
		SSRC:           in.SSRC, // WriteRTP puts the leg's own SSRC and payload type
	}
	p.lastSeq, p.lastTs, p.started = h.SequenceNumber, h.Timestamp, true
	p.mu.Unlock()
	out := &rtp.Packet{Header: h, Payload: in.Payload}
	if err := p.track.WriteRTP(out); err != nil {
		return 0
	}
	return 12 + len(in.Payload)
}

// ---- test-only capture (--capture FILE): what reaches the forwarder, one JSON line per packet ----------------
// Sizes, the header-extension flag and ids, and the first 12 payload bytes (the SFrame header is plain: key id and
// counter). No address, no group id, no slot.
func (s *Server) capture(p *rtp.Packet) {
	var ids []uint8
	if p.Header.Extension {
		ids = p.Header.GetExtensionIDs()
	}
	head := p.Payload
	if len(head) > 12 {
		head = head[:12]
	}
	line, _ := json.Marshal(map[string]any{"len": len(p.Payload), "ext": p.Header.Extension, "ids": ids,
		"pad": p.Header.Padding, "head": hex.EncodeToString(head)})
	select {
	case s.capt <- line:
	default:
	}
}

// captureVideo: a video packet, "in" as it reaches the forwarder, "out" as the forwarder rebuilt it for a leg. The
// first 16 payload bytes (VP8 descriptor, synthetic prefix) are in the clear.
func (s *Server) captureVideo(p *rtp.Packet, dir string) {
	head := p.Payload
	if len(head) > 16 {
		head = head[:16]
	}
	var ids []uint8
	if p.Header.Extension {
		ids = p.Header.GetExtensionIDs()
	}
	line, _ := json.Marshal(map[string]any{"kind": "video", "dir": dir, "len": len(p.Payload), "ext": p.Header.Extension,
		"ids": ids, "pad": p.Header.Padding, "head": hex.EncodeToString(head)})
	select {
	case s.capt <- line:
	default:
	}
}

func (s *Server) captureLoop(path string) {
	f, err := os.OpenFile(path, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o600)
	if err != nil {
		return
	}
	defer f.Close()
	for l := range s.capt {
		_, _ = f.Write(append(l, '\n'))
	}
}

func (s *Server) counts() map[string]int64 {
	s.mu.Lock()
	gs, ps := len(s.groups), s.peers
	s.mu.Unlock()
	st := &s.st
	var cok, cdrop int64
	for _, c := range s.conns {
		cok += c.answers.Load()
		cdrop += c.dropped.Load()
	}
	return map[string]int64{"groups": int64(gs), "peers": int64(ps), "joins": st.joins.Load(), "refused": st.refused.Load(),
		"kicks": st.kicks.Load(), "closed": st.closed.Load(), "pkt_in": st.pktIn.Load(), "bytes_in": st.bytesIn.Load(),
		"pkt_out": st.pktOut.Load(), "bytes_out": st.bytesOut.Load(), "drop_size": st.dropSize.Load(),
		"drop_rate": st.dropRate.Load(), "drop_nopos": st.dropNoPos.Load(), "drop_write": st.dropWrite.Load(),
		"ext_in": st.extIn.Load(), "reused": st.reused.Load(), "join_rate": st.joinRate.Load(),
		"pair_switch": st.pairSwitch.Load(), "lease_out": st.leaseOut.Load(), "consent_ok": cok, "consent_drop": cdrop,
		"pkt_in_video": st.pktInVideo.Load(), "bytes_in_video": st.bytesInVideo.Load(), "pkt_out_video": st.pktOutVideo.Load(),
		"bytes_out_video": st.bytesOutVideo.Load(), "key_frames": st.keyFrames.Load(), "pli": st.pli.Load(),
		"pli_in": st.pliIn.Load(), "nack": st.nack.Load(), "nack_out": st.nackOut.Load(), "resent": st.resent.Load(),
		"drop_busy": st.dropBusy.Load(), "drop_video_cap": st.dropVideoCap.Load(), "drop_desc": st.dropDesc.Load()}
}
