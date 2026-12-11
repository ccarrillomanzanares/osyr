package main

// Consent freshness (RFC 7675 in spirit), on the muxed sockets: the forwarder sends media to a member's address only
// while that address keeps ANSWERING the forwarder's own STUN binding requests (the leg's ICE credentials, a fresh
// transaction id each time), review G6.1 follow-up.
//
// Why: an ICE-lite agent follows whatever pair a check with a valid MESSAGE-INTEGRITY nominates. A member knows its
// own leg's credentials, so it can send a binding request with a forged source address (a third party, the
// "victim") and the pair moves there; spoofed requests could keep it alive. Media then would flow to the victim.
// With consent, nothing but STUN and DTLS goes to an address until it has answered a check whose transaction id only
// the forwarder and that address saw, and media stops within consentTTL once it stops answering. A victim never
// answers (it does not know the leg's password; it never even sees a valid request it could answer for the member),
// and the member cannot answer for it (it does not see the transaction id sent to the victim).
//
// The gate is per remote address on each socket, so an address belongs to one leg at a time (claim): a leg whose
// pair moves to another live leg's address is closed.

import (
	"net"
	"net/netip"
	"sync"
	"sync/atomic"
	"time"

	"github.com/pion/ice/v4"
	"github.com/pion/stun/v4"
)

// How often the forwarder checks consent, and how long one answer keeps media going (tests shorten them).
var (
	consentEvery = 5 * time.Second
	consentTTL   = 15 * time.Second
)

type pendingCheck struct {
	addr netip.AddrPort
	pwd  string
	sent time.Time
}

// consentConn wraps a muxed UDP socket: it swallows the answers to the forwarder's own consent checks and drops
// RTP/RTCP (first byte 128-191) towards an address without fresh consent. STUN (0-3) and DTLS (20-63) pass.
type consentConn struct {
	*net.UDPConn
	mu      sync.RWMutex
	fresh   map[netip.AddrPort]time.Time
	pending map[[stun.TransactionIDSize]byte]pendingCheck
	owner   map[netip.AddrPort]*member
	dropped atomic.Int64 // media packets not sent for want of consent
	answers atomic.Int64 // valid consent answers
}

func newConsentConn(c *net.UDPConn) *consentConn {
	return &consentConn{UDPConn: c, fresh: map[netip.AddrPort]time.Time{},
		pending: map[[stun.TransactionIDSize]byte]pendingCheck{}, owner: map[netip.AddrPort]*member{}}
}

func canon(a netip.AddrPort) netip.AddrPort { return netip.AddrPortFrom(a.Addr().Unmap(), a.Port()) }

// ReadFromAddrPort is what pion's mux reads with (ice.AddrPortReaderWriter).
func (c *consentConn) ReadFromAddrPort(b []byte) (int, netip.AddrPort, error) {
	for {
		n, a, err := c.UDPConn.ReadFromUDPAddrPort(b)
		if err != nil || !c.consentAnswer(b[:n], canon(a)) {
			return n, a, err
		}
	}
}

func (c *consentConn) ReadFrom(b []byte) (int, net.Addr, error) {
	n, a, err := c.ReadFromAddrPort(b)
	if err != nil {
		return n, nil, err
	}
	return n, net.UDPAddrFromAddrPort(a), nil
}

// WriteToAddrPort is what pion's mux writes with.
func (c *consentConn) WriteToAddrPort(b []byte, a netip.AddrPort) (int, error) {
	if len(b) > 0 && b[0] >= 128 && b[0] <= 191 && !c.consented(canon(a)) {
		c.dropped.Add(1)
		return len(b), nil // as if sent: the leg's state machine is not disturbed
	}
	return c.UDPConn.WriteToUDPAddrPort(b, a)
}

func (c *consentConn) WriteTo(b []byte, a net.Addr) (int, error) {
	u, ok := a.(*net.UDPAddr)
	if !ok {
		return 0, net.InvalidAddrError("not UDP")
	}
	return c.WriteToAddrPort(b, u.AddrPort())
}

func (c *consentConn) consented(a netip.AddrPort) bool {
	c.mu.RLock()
	t, ok := c.fresh[a]
	c.mu.RUnlock()
	return ok && time.Since(t) < consentTTL
}

// consentAnswer: is b an answer to one of our checks? (then it is consumed here; a valid success from the address
// the check went to refreshes that address's consent).
func (c *consentConn) consentAnswer(b []byte, from netip.AddrPort) bool {
	if len(b) < 20 || b[0]&0xc0 != 0 || !stun.IsMessage(b) {
		return false
	}
	var id [stun.TransactionIDSize]byte
	copy(id[:], b[8:20])
	c.mu.Lock()
	p, ok := c.pending[id]
	if ok {
		delete(c.pending, id)
	}
	c.mu.Unlock()
	if !ok {
		return false // pion's own (it sends none as ICE-lite) or junk: pion decides
	}
	m := &stun.Message{Raw: append([]byte(nil), b...)}
	if from != p.addr || m.Decode() != nil || m.Type != stun.BindingSuccess ||
		stun.NewShortTermIntegrity(p.pwd).Check(m) != nil {
		return true
	}
	c.mu.Lock()
	c.fresh[from] = time.Now()
	c.mu.Unlock()
	c.answers.Add(1)
	return true
}

// check sends one consent check to a, as the leg's controlled agent: USERNAME "remote:local", the remote password.
func (c *consentConn) check(a netip.AddrPort, user, pwd string) {
	msg, err := stun.Build(stun.TransactionID, stun.BindingRequest, stun.NewUsername(user),
		ice.AttrControlled(1), ice.PriorityAttr(1<<24), stun.NewShortTermIntegrity(pwd), stun.Fingerprint)
	if err != nil {
		return
	}
	now := time.Now()
	c.mu.Lock()
	for id, p := range c.pending { // unanswered checks are forgotten after consentTTL
		if now.Sub(p.sent) > consentTTL {
			delete(c.pending, id)
		}
	}
	for x, t := range c.fresh {
		if now.Sub(t) > 4*consentTTL {
			delete(c.fresh, x)
		}
	}
	if len(c.pending) < 100000 {
		c.pending[msg.TransactionID] = pendingCheck{addr: a, pwd: pwd, sent: now}
	}
	c.mu.Unlock()
	_, _ = c.UDPConn.WriteToUDPAddrPort(msg.Raw, a)
}

// claim: a becomes m's address; false if another live leg holds it.
func (c *consentConn) claim(a netip.AddrPort, m *member) bool {
	c.mu.Lock()
	defer c.mu.Unlock()
	if o := c.owner[a]; o != nil && o != m && !o.gone.Load() {
		return false
	}
	c.owner[a] = m
	return true
}

// release: a is no longer m's (a pair change, a leave); its consent goes with it.
func (c *consentConn) release(a netip.AddrPort, m *member) {
	c.mu.Lock()
	if c.owner[a] == m {
		delete(c.owner, a)
		delete(c.fresh, a)
	}
	c.mu.Unlock()
}

// consentLoop: one per leg, until it leaves. A new pair is checked at once (no media until it answers), then every
// consentEvery.
func (s *Server) consentLoop(m *member) {
	t := time.NewTicker(consentEvery)
	defer t.Stop()
	var cur netip.AddrPort
	defer func() {
		if cur.IsValid() {
			m.cc.release(cur, m)
		}
	}()
	for {
		select {
		case <-m.done:
			return
		case a := <-m.pairCh:
			if cur.IsValid() && cur != a {
				m.cc.release(cur, m)
			}
			cur = a
			m.cc.check(cur, m.user, m.pwd)
		case <-t.C:
			if cur.IsValid() {
				m.cc.check(cur, m.user, m.pwd)
			}
		}
	}
}
