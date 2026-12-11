package ticket

import (
	"strings"
	"testing"
	"time"
)

// The same vector is checked by tests/group_sfu_cases.py against call-server.py's sfu_ticket.
const (
	vecRoom   = "00112233445566778899aabbccddeeff"
	vecGroup  = "ead61f5379b22d5585724dd670320e85"
	vecTicket = "1.ead61f5379b22d5585724dd670320e85.3.8.1000000000.j.540929beae4a91f1fd13b2f24baa12b3ee44a64697bbafe96ad4ca7a873e7c89"
)

var secret = []byte(strings.Repeat("k", 40))

func TestVector(t *testing.T) {
	if g := GroupID(secret, vecRoom); g != vecGroup {
		t.Fatalf("group id %s", g)
	}
	if s := Make(secret, Ticket{Group: vecGroup, Slot: 3, Max: 8, Exp: 1000000000, Kind: Join}); s != vecTicket {
		t.Fatalf("ticket %s", s)
	}
	tk, err := Parse(secret, vecTicket, time.Unix(1000000000-60, 0), 25)
	if err != nil || tk.Slot != 3 || tk.Max != 8 || tk.Group != vecGroup || tk.Kind != Join {
		t.Fatalf("parse %v %v", tk, err)
	}
}

func TestRefused(t *testing.T) {
	now := time.Unix(1000000000-60, 0)
	ok := func(s string) bool { _, err := Parse(secret, s, now, 25); return err == nil }
	flip := func(i int) string { b := []byte(vecTicket); b[i] ^= 1; return string(b) }
	cases := map[string]string{
		"mac changed":     flip(len(vecTicket) - 1),
		"slot changed":    strings.Replace(vecTicket, ".3.8.", ".4.8.", 1),
		"max changed":     strings.Replace(vecTicket, ".3.8.", ".3.9.", 1),
		"kind changed":    strings.Replace(vecTicket, ".j.", ".k.", 1),
		"empty":           "",
		"leading zero":    Make(secret, Ticket{Group: vecGroup, Slot: 3, Max: 8, Exp: 1000000000, Kind: Join})[:0] + "1." + vecGroup + ".03.8.1000000000.j." + strings.Repeat("0", 64),
		"other secret":    Make([]byte(strings.Repeat("x", 40)), Ticket{Group: vecGroup, Slot: 3, Max: 8, Exp: 1000000000, Kind: Join}),
		"unknown kind":    Make(secret, Ticket{Group: vecGroup, Slot: 3, Max: 8, Exp: 1000000000, Kind: 'z'}),
		"max above limit": Make(secret, Ticket{Group: vecGroup, Slot: 3, Max: 26, Exp: 1000000000, Kind: Join}),
		"max 1":           Make(secret, Ticket{Group: vecGroup, Slot: 3, Max: 1, Exp: 1000000000, Kind: Join}),
		"uppercase group": Make(secret, Ticket{Group: strings.ToUpper(vecGroup), Slot: 3, Max: 8, Exp: 1000000000, Kind: Join}),
		"too long a life": Make(secret, Ticket{Group: vecGroup, Slot: 3, Max: 8, Exp: 1000000000 + MaxTTL, Kind: Join}),
		"extra field":     vecTicket + ".x",
	}
	for name, s := range cases {
		if ok(s) {
			t.Errorf("%s: accepted", name)
		}
	}
	if _, err := Parse(secret, vecTicket, time.Unix(1000000001, 0), 25); err == nil {
		t.Error("expired ticket accepted")
	}
	if _, err := Parse([]byte("short"), vecTicket, now, 25); err == nil {
		t.Error("short secret accepted")
	}
}
