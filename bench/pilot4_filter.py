#!/usr/bin/env python3
"""OSYR — training pilot 4: two more things that must not be learned from the data (pilot 3 failed its gate;
docs/TRAINING-LOG.md, 11 Dec 2026, and docs/TRAINING-PILOT4.md).

    bench/pilot4_filter.py FILE.jsonl [...]     a report: how many conversations each rule touches, with examples

1. Self-caused errors, MASKED, not dropped. A tool result whose code says the call itself was wrong (BAD_ARGS, USAGE,
   REPEATED, USE_OSYR_TOOL, NOT_FOUND, BAD_WHEN...) means the assistant turn that made the call is a broken call. The
   trainer trains on every assistant turn, so the 4B learned them (a diagram with an empty `from` and no description,
   answered BAD_ARGS, in the base's own passing replay). mask_turns(conv) is the list of those assistant messages'
   indices; pilot2_data.py --pilot4 writes it into each conversation ("mask_turns") and the trainer
   (~/lambda-run/remote/pilot3_train.py, render()) keeps those turns in the context but out of the loss. The turn
   after the error (the corrected call, the answer) stays in the loss: that is the recovery the model should learn.
   Codes that come from the machine or the person (NET_NO_LINK, USER_DECLINED, FILES_NONE, EXIT_NONZERO...) are not
   self-caused and stay.
2. A service started and the answer written without looking (25 of the teacher's 62 service-start conversations in
   pilot 3): unchecked_start(conv) is a reason to DROP the conversation. A start is `systemctl start|restart|reload|
   enable --now|try-restart UNIT` (or `service UNIT start`); it is checked when, after it, in the same command or in a
   later call, something looks at that unit (status, is-active, show, journalctl -u, list-units naming it) or, for a
   network service (networkd, resolved, wpa_supplicant...), the network itself (net status, ping, curl, resolvectl, nslookup).
"""
import collections
import json
import re
import sys

SELF_CAUSED = {"BAD_ARGS", "USAGE", "REPEATED", "USE_OSYR_TOOL", "UNKNOWN_COMMAND", "BAD_WHEN", "BAD_TIME",
               "BAD_ADDRESS", "BOX_BAD_NAME", "A11Y_BAD_ZOOM", "UI_UNKNOWN_ACCENT"}
SHELL_TOOLS = {"shell", "run_shell", "sh"}

START = re.compile(r"\bsystemctl\b((?:\s+-\S+)*)\s+(start|restart|reload|try-restart|reload-or-restart|enable)\b"
                   r"((?:\s+-\S+)*)((?:\s+[\w@.:\\-]+)+)")
SERVICE_START = re.compile(r"\bservice\s+([\w@.-]+)\s+(start|restart|reload)\b")
LOOK = re.compile(r"\bsystemctl\b[^|;&]*\b(status|is-active|is-failed|show|list-units|list-units)\b|"
                  r"\bservice\s+[\w@.-]+\s+status\b|\bjournalctl\b[^|;&]*\s-[a-z]*u\b")
NETWORK = re.compile(r"\bnet\s+status\b|\bping\b|\bcurl\b|\bresolvectl\b|\bnslookup\b|\bdig\b|\bnet\s+wifi\b|\bhost\s")


NETWORK_UNIT = re.compile(r"network|resolv|dns|dhcp|wpa|iwd|connman|networkmanager|avahi|chrony|ntp|timesyncd|dnsmasq|unbound")


def calls_of(conv):
    """[(message index, call id or None, tool name, command text or None)] in order."""
    out = []
    for i, m in enumerate(conv.get("messages") or []):
        if m.get("role") != "assistant":
            continue
        for c in m.get("tool_calls") or []:
            fn = c.get("function", c)
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args) if args.strip() else {}
                except ValueError:
                    args = {}
            cmd = args.get("command") if isinstance(args, dict) else None
            out.append((i, c.get("id"), fn.get("name"), cmd if isinstance(cmd, str) else None))
    return out


def result_code(m):
    text = m.get("content") or ""
    if isinstance(text, str) and text.lstrip().startswith("{"):
        try:
            j = json.loads(text)
        except ValueError:
            return None
        if isinstance(j, dict) and j.get("ok") is False:
            return j.get("code")
    return None


def mask_turns(conv):
    """Indices of the assistant messages whose calls ALL got a self-caused error. The trainer's unit is the whole
    turn (every call of it is one target), so a turn that mixes a failed call with a good one stays in the loss."""
    msgs = conv.get("messages") or []
    code, last = {}, None   # tool_call_id -> result code; and the latest assistant message for results without an id
    pos = collections.defaultdict(list)   # assistant index -> the ids of its calls (None when a call has none)
    for i, m in enumerate(msgs):
        if m.get("role") == "assistant":
            last = i
            for n, c in enumerate(m.get("tool_calls") or []):
                pos[i].append(c.get("id") or f"@{i}.{n}")
        elif m.get("role") == "tool" and last is not None:
            cid = m.get("tool_call_id")
            if cid not in code and not any(cid in ids for ids in pos.values()):
                # (a result with no known id answers the first call of the latest turn that has none answered)
                cid = next((x for x in pos[last] if x.startswith("@") and x not in code), cid)
            code[cid] = result_code(m)
    return sorted(i for i, ids in pos.items() if ids and all(code.get(x) in SELF_CAUSED for x in ids))


REDIRECT = re.compile(r"(?:\d*|&)>>?&?\s*[^\s;|&()]*|\d*<\s*[^\s;|&()]+")


def strip_redirects(cmd):
    """The command without 2>&1, 2>/dev/null, >FILE, &>FILE, <FILE: none of them is a unit name."""
    return REDIRECT.sub(" ", cmd)


def names_unit(text, unit):
    """The unit as a word of the command (`status sshd` does not name ssh; `ssh.service` names ssh)."""
    return re.search(r"(?<![\w@.-])" + re.escape(unit) + r"(?:\.service)?(?![\w@.-])", text) is not None


def units_started(cmd):
    """The unit names a command starts (restarts, enables...), [] for none."""
    names = []
    cmd = strip_redirects(cmd)
    for m in START.finditer(cmd):
        if m.group(2) == "enable" and "--now" not in (m.group(1) + m.group(3)):
            continue   # (enable alone starts nothing)
        names += [w for w in m.group(4).split() if not w.startswith("-")]
    names += [m.group(1) for m in SERVICE_START.finditer(cmd)]
    return names


def unchecked_start(conv):
    """None, or a short reason: a service was started and nothing after the start looked at it."""
    cs = [c for c in calls_of(conv) if c[3] and (c[2] in SHELL_TOOLS or c[2] == "osyr")]
    for n, (_, _, _, cmd) in enumerate(cs):
        cmd = strip_redirects(cmd)
        units = units_started(cmd) if re.search(r"\bsystemctl\b|\bservice\b", cmd) else []
        if not units:
            continue
        # what comes after the start: the rest of its own command, then the later calls
        starts = [m.end() for m in list(START.finditer(cmd)) + list(SERVICE_START.finditer(cmd))]
        after = [cmd[max(starts):]] + [strip_redirects(c[3]) for c in cs[n + 1:]]
        bare = {u.split(".")[0] for u in units}
        unseen = []
        for u in sorted(bare):   # every unit started needs its own look
            ok = False
            for text in after:
                if LOOK.search(text) and names_unit(text, u):
                    ok = True
                elif NETWORK.search(text) and NETWORK_UNIT.search(u):
                    ok = True
                elif re.search(r"\bsystemctl\b[^|;&]*\b(status|is-active|is-failed)\b", text) and not re.search(
                        r"\b(status|is-active|is-failed)\s+[\w@.-]+", text):
                    ok = True   # (a status with no name: everything)
                if ok:
                    break
            if not ok:
                unseen.append(u)
        if unseen:
            return "service started, never checked: " + ", ".join(unseen)[:60]
    return None


def main(paths):
    if not paths:
        print(__doc__)
        return 2
    n = masked_convs = masked_turns = 0
    unchecked = collections.Counter()
    ex = []
    codes = collections.Counter()
    for p in paths:
        for line in open(p):
            if not line.strip():
                continue
            c = json.loads(line)
            n += 1
            mt = mask_turns(c)
            if mt:
                masked_convs += 1
                masked_turns += len(mt)
            r = unchecked_start(c)
            if r:
                unchecked[c.get("source", "?")] += 1
                if len(ex) < 6:
                    ex.append(f"{c['id']}: {r}")
            for m in c["messages"]:
                if m.get("role") == "tool" and result_code(m) in SELF_CAUSED:
                    codes[result_code(m)] += 1
    print(f"{n} conversations: {masked_convs} with masked turns ({masked_turns} turns); "
          f"{sum(unchecked.values())} start a service without checking {dict(unchecked)}")
    print("  self-caused results:", dict(codes.most_common()))
    for e in ex:
        print("    " + e)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
