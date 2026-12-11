// sfu-load: synthetic members for osyr-sfu (docs/GROUP-CALLS-PLAN.md 7.6, piece G6 load test). It starts
// --groups groups of --members members, each one PeerConnection to the forwarder made exactly as the page makes it
// (one sendonly + members-1 recvonly audio m-lines, join ticket, POST join), sends 50 packets/s of 91-byte payloads
// shaped like sealed voice frames (an 11-byte SFrame-like header + 80 bytes) for --seconds, and checks that every
// member received every other member's packets byte for byte. With --sfu-pid it measures the forwarder's CPU
// (utime+stime from /proc) over the sending window. With --send-ext every sent packet carries an RTP header
// extension (an audio-level-like one, id 1): the forwarder must not pass it on (checked on receipt).
// Output: one JSON object on stdout. Test tool only: never on the live server.
package main

import (
	"bytes"
	"crypto/rand"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"github.com/pion/logging"
	"github.com/pion/rtp"
	"github.com/pion/webrtc/v4"
	"osyr.org/sfu/internal/ticket"
)

const payloadLen = 91

type client struct {
	group, slot int
	pc          *webrtc.PeerConnection
	track       *webrtc.TrackLocalStaticRTP
	mu          sync.Mutex
	got         map[int]int // source slot -> packets received intact
	bad         int         // packets whose payload was changed
	ext         int         // packets that arrived with a header extension
	connected   chan struct{}
	sent        atomic.Int64
}

var bytesRecv, pktRecv, bytesSent, pktSent atomic.Int64

func payload(group, slot int, seq uint16) []byte {
	b := make([]byte, payloadLen)
	b[0] = 0x9a // looks like an SFrame header byte (X=1, KID length, counter): opaque to the forwarder
	binary.BigEndian.PutUint16(b[1:], uint16(group))
	binary.BigEndian.PutUint16(b[3:], uint16(slot))
	binary.BigEndian.PutUint16(b[5:], seq)
	for i := 11; i < payloadLen; i++ {
		b[i] = byte(i*7) ^ byte(slot) ^ byte(seq)
	}
	return b
}

func cpuTicks(pid int) int64 {
	b, err := os.ReadFile(fmt.Sprintf("/proc/%d/stat", pid))
	if err != nil {
		return -1
	}
	s := string(b)
	f := strings.Fields(s[strings.LastIndexByte(s, ')')+2:])
	u, _ := strconv.ParseInt(f[11], 10, 64)
	k, _ := strconv.ParseInt(f[12], 10, 64)
	return u + k
}

func rssKB(pid int) int64 {
	b, err := os.ReadFile(fmt.Sprintf("/proc/%d/status", pid))
	if err != nil {
		return -1
	}
	for _, l := range strings.Split(string(b), "\n") {
		if strings.HasPrefix(l, "VmRSS:") {
			v, _ := strconv.ParseInt(strings.Fields(l)[1], 10, 64)
			return v
		}
	}
	return -1
}

func main() {
	url := flag.String("url", "http://127.0.0.1:8096/v1", "the forwarder's signalling URL")
	secretFile := flag.String("secret-file", "", "the shared secret (to make join tickets as the call server does)")
	groups := flag.Int("groups", 30, "groups")
	members := flag.Int("members", 8, "members per group")
	seconds := flag.Int("seconds", 60, "seconds of sending")
	sfuPid := flag.Int("sfu-pid", 0, "the forwarder's pid, to measure its CPU")
	sendExt := flag.Bool("send-ext", false, "put an RTP header extension on every sent packet")
	flag.Parse()
	raw, err := os.ReadFile(*secretFile)
	if err != nil {
		fmt.Fprintln(os.Stderr, "secret file")
		os.Exit(2)
	}
	secret := bytes.TrimSpace(raw)

	me := &webrtc.MediaEngine{}
	_ = me.RegisterCodec(webrtc.RTPCodecParameters{RTPCodecCapability: webrtc.RTPCodecCapability{MimeType: webrtc.MimeTypeOpus,
		ClockRate: 48000, Channels: 2}, PayloadType: 111}, webrtc.RTPCodecTypeAudio)
	se := webrtc.SettingEngine{}
	se.LoggerFactory = &logging.DefaultLoggerFactory{Writer: io.Discard, DefaultLogLevel: logging.LogLevelDisabled, ScopeLevels: map[string]logging.LogLevel{}}
	se.SetIncludeLoopbackCandidate(true)
	se.SetNetworkTypes([]webrtc.NetworkType{webrtc.NetworkTypeUDP4})
	se.SetIPFilter(func(ip net.IP) bool { return ip.IsLoopback() })
	api := webrtc.NewAPI(webrtc.WithMediaEngine(me), webrtc.WithSettingEngine(se))

	var all []*client
	t0 := time.Now()
	for g := 0; g < *groups; g++ {
		gid := make([]byte, 16)
		_, _ = rand.Read(gid)
		for sl := 0; sl < *members; sl++ {
			c, err := connect(api, *url, ticket.Make(secret, ticket.Ticket{Group: hex.EncodeToString(gid), Slot: sl, Max: *members,
				Exp: time.Now().Unix() + 60, Kind: ticket.Join}), g, sl, *members)
			if err != nil {
				fmt.Fprintf(os.Stderr, "join %d/%d: %v\n", g, sl, err)
				os.Exit(1)
			}
			all = append(all, c)
		}
	}
	for _, c := range all {
		select {
		case <-c.connected:
		case <-time.After(30 * time.Second):
			fmt.Fprintln(os.Stderr, "a member did not connect")
			os.Exit(1)
		}
	}
	setup := time.Since(t0)
	time.Sleep(time.Second)

	c0 := int64(-1)
	if *sfuPid > 0 {
		c0 = cpuTicks(*sfuPid)
	}
	start := time.Now()
	stop := make(chan struct{})
	var wg sync.WaitGroup
	for _, c := range all {
		wg.Add(1)
		go func(c *client) {
			defer wg.Done()
			tk := time.NewTicker(20 * time.Millisecond)
			defer tk.Stop()
			var seq uint16
			ts := uint32(0)
			for {
				select {
				case <-stop:
					return
				case <-tk.C:
				}
				p := &rtp.Packet{Header: rtp.Header{Version: 2, PayloadType: 111, SequenceNumber: seq, Timestamp: ts, SSRC: 1},
					Payload: payload(c.group, c.slot, seq)}
				if *sendExt {
					_ = p.Header.SetExtension(1, []byte{0x7f})
				}
				if c.track.WriteRTP(p) == nil {
					c.sent.Add(1)
					pktSent.Add(1)
					bytesSent.Add(int64(12 + payloadLen))
				}
				seq++
				ts += 960
			}
		}(c)
	}
	time.Sleep(time.Duration(*seconds) * time.Second)
	close(stop)
	wg.Wait()
	el := time.Since(start).Seconds()
	c1 := int64(-1)
	rss := int64(-1)
	if *sfuPid > 0 {
		c1 = cpuTicks(*sfuPid)
		rss = rssKB(*sfuPid)
	}
	time.Sleep(500 * time.Millisecond)

	// every member heard every other, intact: at least 98 % of what each sender really sent (the load tool itself
	// may send a little under 50/s on a busy machine; that is the tool, not the forwarder)
	want := int(float64(*seconds) * 50 * 0.9)
	short, bad, ext := 0, 0, 0
	minGot, minRatio := 1<<30, 1.0
	for _, c := range all {
		c.mu.Lock()
		for _, o := range all {
			if o.group != c.group || o.slot == c.slot {
				continue
			}
			sl := o.slot
			if c.got[sl] < minGot {
				minGot = c.got[sl]
			}
			r := float64(c.got[sl]) / float64(max(1, o.sent.Load()))
			if r < minRatio {
				minRatio = r
			}
			if r < 0.98 || c.got[sl] < want/2 {
				short++
			}
		}
		bad += c.bad
		ext += c.ext
		c.mu.Unlock()
	}
	for _, c := range all {
		_ = c.pc.Close()
	}
	cpu := -1.0
	if c0 >= 0 && c1 >= 0 {
		cpu = float64(c1-c0) / 100.0 / el * 100 // percent of one core (USER_HZ = 100)
	}
	// wire bitrate of the forwarder over IPv4: RTP + SRTP tag (10, AES-CM-HMAC-SHA1-80; 16 with AES-GCM) + UDP 8 + IP 20
	in := float64(pktSent.Load()) / el
	out := float64(pktRecv.Load()) / el
	res := map[string]any{
		"groups": *groups, "members": *members, "connections": len(all), "seconds": el, "setup_s": setup.Seconds(),
		"pkt_in_per_s": in, "pkt_out_per_s": out,
		"mbit_in_wire": in * float64(12+payloadLen+10+28) * 8 / 1e6, "mbit_out_wire": out * float64(12+payloadLen+10+28) * 8 / 1e6,
		"sfu_cpu_pct_of_one_core": cpu, "sfu_rss_kb": rss,
		"min_packets_from_one_member": minGot, "min_share_of_sent": minRatio, "pairs_short": short, "payload_changed": bad,
		"arrived_with_extension": ext, "ok": short == 0 && bad == 0 && ext == 0,
	}
	b, _ := json.Marshal(res)
	fmt.Println(string(b))
	if short != 0 || bad != 0 || ext != 0 {
		os.Exit(1)
	}
}

func connect(api *webrtc.API, url, tk string, group, slot, members int) (*client, error) {
	pc, err := api.NewPeerConnection(webrtc.Configuration{})
	if err != nil {
		return nil, err
	}
	c := &client{group: group, slot: slot, pc: pc, got: map[int]int{}, connected: make(chan struct{})}
	c.track, _ = webrtc.NewTrackLocalStaticRTP(webrtc.RTPCodecCapability{MimeType: webrtc.MimeTypeOpus, ClockRate: 48000, Channels: 2}, "a", "s")
	if _, err := pc.AddTransceiverFromTrack(c.track, webrtc.RTPTransceiverInit{Direction: webrtc.RTPTransceiverDirectionSendonly}); err != nil {
		return nil, err
	}
	for i := 0; i < members-1; i++ {
		if _, err := pc.AddTransceiverFromKind(webrtc.RTPCodecTypeAudio, webrtc.RTPTransceiverInit{Direction: webrtc.RTPTransceiverDirectionRecvonly}); err != nil {
			return nil, err
		}
	}
	var once sync.Once
	pc.OnConnectionStateChange(func(s webrtc.PeerConnectionState) {
		if s == webrtc.PeerConnectionStateConnected {
			once.Do(func() { close(c.connected) })
		}
	})
	pc.OnTrack(func(tr *webrtc.TrackRemote, _ *webrtc.RTPReceiver) {
		go func() {
			buf := make([]byte, 1500)
			var p rtp.Packet
			for {
				n, _, err := tr.Read(buf)
				if err != nil {
					return
				}
				if p.Unmarshal(buf[:n]) != nil {
					continue
				}
				pktRecv.Add(1)
				bytesRecv.Add(int64(n))
				pl := p.Payload
				c.mu.Lock()
				if p.Header.Extension {
					c.ext++
				}
				if len(pl) == payloadLen {
					g, sl, seq := int(binary.BigEndian.Uint16(pl[1:])), int(binary.BigEndian.Uint16(pl[3:])), binary.BigEndian.Uint16(pl[5:])
					if g == c.group && bytes.Equal(pl, payload(g, sl, seq)) {
						c.got[sl]++
					} else {
						c.bad++
					}
				} else {
					c.bad++
				}
				c.mu.Unlock()
			}
		}()
	})
	off, err := pc.CreateOffer(nil)
	if err != nil {
		return nil, err
	}
	done := webrtc.GatheringCompletePromise(pc)
	if err := pc.SetLocalDescription(off); err != nil {
		return nil, err
	}
	<-done
	body, _ := json.Marshal(map[string]string{"op": "join", "ticket": tk, "sdp": pc.LocalDescription().SDP})
	r, err := http.Post(url, "application/json", bytes.NewReader(body))
	if err != nil {
		return nil, err
	}
	defer r.Body.Close()
	var a struct{ R, SDP string }
	if err := json.NewDecoder(r.Body).Decode(&a); err != nil || a.R != "ok" {
		return nil, fmt.Errorf("join answer %d %q", r.StatusCode, a.R)
	}
	if err := pc.SetRemoteDescription(webrtc.SessionDescription{Type: webrtc.SDPTypeAnswer, SDP: a.SDP}); err != nil {
		return nil, err
	}
	return c, nil
}
