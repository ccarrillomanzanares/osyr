// Package ticket makes and checks the short-lived tickets the call server (scripts/call-server.py, op group.sfu)
// gives to admitted members of a group call, and the kick/end tickets it sends to the forwarder itself
// (docs/GROUP-CALLS-PLAN.md 7.6). Both sides hold one shared secret (like coturn's REST secret, turn.cred).
//
//	ticket = "1.<group 32 hex>.<slot>.<max>.<expiry unix s>.<kind>.<mac 64 hex>"
//	mac    = HMAC-SHA256(secret, "osyr-sfu ticket v1|" + everything before ".<mac>")
//	kind   = "j" (a member joins), "k" (kick that slot), "e" (the group ended: everybody out),
//	         "r" (renew that slot's lease: the call server still counts it as a member)
//
// The group id is HMAC-SHA256(secret, "osyr-sfu group v1|" + room)[:16] made by the call server: the forwarder
// never learns the room id of the link.
package ticket

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"strconv"
	"strings"
	"time"
)

// MaxTTL is the longest a ticket may live (the call server gives 60 s); a longer one is refused.
const MaxTTL = 300

// Kinds.
const (
	Join  = 'j'
	Kick  = 'k'
	End   = 'e'
	Renew = 'r'
)

// Ticket is a checked ticket.
type Ticket struct {
	Group string // 32 lowercase hex
	Slot  int    // 0..65535
	Max   int    // members of the group, 2..
	Exp   int64  // unix seconds
	Kind  byte
	MAC   string // the ticket's MAC (hex): a join ticket is used once, remembered by it until Exp
}

// ErrBad is every refusal: the caller answers "gone" whatever the reason.
var ErrBad = errors.New("bad ticket")

func mac(secret []byte, body string) string {
	m := hmac.New(sha256.New, secret)
	m.Write([]byte("osyr-sfu ticket v1|" + body))
	return hex.EncodeToString(m.Sum(nil))
}

// GroupID is what the call server sends as the group: the room never reaches the forwarder.
func GroupID(secret []byte, room string) string {
	m := hmac.New(sha256.New, secret)
	m.Write([]byte("osyr-sfu group v1|" + room))
	return hex.EncodeToString(m.Sum(nil)[:16])
}

// Make returns the ticket string (the call server's code is the reference; this one is for tests and the load tool).
func Make(secret []byte, t Ticket) string {
	body := fmt.Sprintf("1.%s.%d.%d.%d.%c", t.Group, t.Slot, t.Max, t.Exp, t.Kind)
	return body + "." + mac(secret, body)
}

func isHex(s string, n int) bool {
	if len(s) != n {
		return false
	}
	for _, c := range s {
		if !(c >= '0' && c <= '9' || c >= 'a' && c <= 'f') {
			return false
		}
	}
	return true
}

func smallInt(s string, max int64) (int64, bool) {
	if len(s) == 0 || len(s) > 12 || (len(s) > 1 && s[0] == '0') {
		return 0, false
	}
	for _, c := range s {
		if c < '0' || c > '9' {
			return 0, false
		}
	}
	v, err := strconv.ParseInt(s, 10, 64)
	return v, err == nil && v <= max
}

// Parse checks shape, MAC and time. maxMembers bounds Max.
func Parse(secret []byte, s string, now time.Time, maxMembers int) (Ticket, error) {
	var t Ticket
	if len(secret) < 32 || len(s) > 200 {
		return t, ErrBad
	}
	p := strings.Split(s, ".")
	if len(p) != 7 || p[0] != "1" || !isHex(p[1], 32) || len(p[5]) != 1 || !isHex(p[6], 64) {
		return t, ErrBad
	}
	if !hmac.Equal([]byte(mac(secret, strings.Join(p[:6], "."))), []byte(p[6])) {
		return t, ErrBad
	}
	slot, ok1 := smallInt(p[2], 65535)
	mx, ok2 := smallInt(p[3], int64(maxMembers))
	exp, ok3 := smallInt(p[4], 1<<40)
	k := p[5][0]
	if !ok1 || !ok2 || !ok3 || mx < 2 || (k != Join && k != Kick && k != End && k != Renew) {
		return t, ErrBad
	}
	n := now.Unix()
	if exp < n || exp > n+MaxTTL {
		return t, ErrBad
	}
	return Ticket{Group: p[1], Slot: int(slot), Max: int(mx), Exp: exp, Kind: k, MAC: p[6]}, nil
}
