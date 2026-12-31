---
id: when-you-call
title: What happens when you make a private call
summary: From "call Ana" to her voice: the room on the call server, the link by mail, the keys and the check code, the media helper and the relay.
order: 380
kind: journey
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py
  - scripts/call-server.py
pieces: [calls, assistant, everyday-tools]
commit: 981e7eb9
---

This journey is a **private 1:1 call** started with `osyr call private`, the way the assistant does it when you say "call Ana". A phone ([[glossary#sip|SIP]]) call is a different path ([[calls]]). The numbers below are in
the order things happen; the names in bold are the programs at work. The assistant starts the command, but it never sees the link, the keys or the check code.

## Asking and setting up the room {#setup}

1. **osyr-chat** runs `osyr call private Ana`, and **osyr** reaches `private_call()` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#private_call}}. It looks up Ana in the contacts ([[everyday-tools]]); there must be exactly one.
   `route()` chooses a **ring** if Ana has an OSYR call card, or a **mail** to her address.
2. **The question.** Sending something to a person is risk `send`, so it asks you every time, naming Ana (and the address for mail). In the chat, the command returns `CONFIRM_REQUIRED` and a token; the chat asks and
   comes back with the token only after your yes ([[assistant]]). The link is never in the question.
3. **The room.** `make_room()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py#make_room}}) draws a 32-byte secret `s`, derives the room id and a join hash from it, asks **call-server.py** for a proof-of-work challenge, solves it (16 zero bits) and calls `room.create`. The server answers with a
   `cap` (a capability that only the caller has). The link is the page's address plus `#v1.` and `s`; the part after `#` never goes to the server.

## Reaching Ana {#reach}

4. **By mail:** `send_link_mail()` sends the invitation through the Mail application with the link in it (Mail's own rules apply). If the answer says the mail may have left, the room is kept and the command says not to send it again.
   **By ring:** `ring_seal()` seals the secret to Ana's card key and `box.ring` drops it in her mailbox on the server; **osyr-calld-ring** on her computer, which keeps a long poll on that mailbox, opens it and shows a notice
   (Super+Alt+A answers, Super+Alt+H refuses, within 40 s).
   **By mail to a verified contact** the invitation also carries `X-OSYR-Ring` tags; if Ana turned on ring mode, her **osyr-mail-ring** checks them and rings the same way, after a `room.peek` shows the room is still waiting ([[calls#ring-mode]]).
5. **start_session()** starts a detached process, `private._main_session`, and gives it the secret on its standard input (never in its arguments). A window opens for the check code, and you see "waiting" and a notice.
   The command returns; the call goes on in that process.

## Making the keys {#keys}

6. Ana opens the link (the page, in her browser, or her OSYR after a ring). **Her side (b)** calls `room.join` with the join secret and sends the **commit** to the key it will reveal ([[calls#handshake]]).
7. **Your side (a)**, in `Peer` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}}), is long-polling `room.recv`. It answers **hello** with a fresh [[glossary#x-wing|X-Wing]] public key. Ana encapsulates and sends **reveal** and **confirm**; you check the commit, decapsulate and send your **confirm**
   (`Caller` and `Guest` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py}}).
8. Both sides derive the same keys. The first event is `code`: **four pictures** are chosen from a hash of the room, your public key and her nonce. `Session.tell_code()` shows them in a notice and says them aloud on your
   computer (unless you turned that off with `osyr call say-code off`). If you called a card with a proven key, the pictures wait for the **identity proof** (`id` and `idok`, 15 s at most); a contact you verified before gets "verified contact" instead. If the call ends before the other side's proof is accepted, the notice depends on why: a warning after a wrong, late or malformed one, otherwise usually that the call ended before it was verified, and the plain notice after your own hang-up ([[calls#rings]]). You and Ana say the pictures to each other. With a card, both sides also compute a **pair ring key** from the same exchange; it is kept only for a verified contact, and is what lets Ana's computer trust a later invitation by mail ([[calls#ring-mode]]).

## Making the sound {#sound}

9. After the keys, `_start_media()` asks the server for short-lived **TURN** credentials (`turn.cred`) and starts **osyr-call-rtc**. It gives the helper the two media keys through its standard input (`give_keys`), then sends `start` with the role
   (`offer` for you). The helper never sees the secret.
10. The helper makes the [[glossary#webrtc|WebRTC]] offer; Python **seals** it with the signalling key and posts it as a blob (`room.send`). Ana's side answers the same way. Network candidates follow, also sealed. The server sees only blobs.
11. WebRTC (**libdatachannel**) finds a path: directly if it can, through the relay if it must. When it is up, the helper says `connected`.
12. **The guard.** The helper keeps your microphone silent until it has sealed and sent frames and received one of Ana's. If this does not happen within 3 seconds of `connected`, the call stops with `no_frames` (the code you see is
    `NOT_PRIVATE`). Then the first real voice frames go out, each sealed
    under the media key and padded to a fixed size. The `guard` event tells Python, which traces it. A network change makes both sides try new connections for up to 45 seconds before the call ends.

## Hanging up {#end}

13. `osyr call hangup` (or Ana's side) ends it: `Session.finish` asks the `Peer` to hang up, which sends a sealed `bye`, stops the helper and calls `room.end` (the server forgets the room 10 s later and the link is spent); then the history gets one line (`store.add_history`).
    The trace in `tools.log` has the reason code (`ENDED`, `ENDED_OTHER`, `NOT_SECURE`, `NOT_PRIVATE`...), never a name or a link.
