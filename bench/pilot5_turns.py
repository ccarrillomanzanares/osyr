#!/usr/bin/env python3
"""OSYR — pilot 5 (docs/TRAINING-PILOT5.md): every assistant turn trained with the tools and system text of the request
it answered, not with the last request's.

Under OSYR_APP_TOOLS="named" the list of tools changes inside a conversation: an application's tools come in and its
`use_` tool goes when it opens, and its note joins the system text. Pilots 3 and 4 rendered every turn with the last
request's list (bench/sft_data.py kept only that one), so a first `use_news` call was trained under a list that had the
news tools and no `use_news`: 45 % of pilot 4's conversations taught calling a tool the list did not have, and the
fine-tuned model, given an application's tools from the start, opened another one (docs/TRAINING-LOG.md, pilot 4).

bench/sft_data.py now writes, per assistant turn, which logged request it answered ("turns", "tool_lists",
"systems"). Here:

- unlisted(): the turns that call a tool their own request did not list (the chat still answers a `use_` of an open
  application, or a made-up name with UNKNOWN_TOOL): kept in the context, out of the loss;
- segments(): a conversation as the trainer's records, one per run of consecutive turns answered under the same
  tools and system text: the messages up to that run's last turn, that request's system text and tools, and every
  turn before the run (and the masked ones) in "mask_turns" (context, not loss). pilot4_train.py's render() needs no
  change: each record is exactly the requests the chat sent;
- check(): the hard check on the records as the trainer reads them: no turn in the loss calls a tool missing from
  its record's list. bench/pilot2_data.py --pilot5 writes nothing when one does.
- Under OSYR_APP_TOOLS="fixed" (docs/TRAINING-ROUND-FIXED.md) the list never changes, so the record's list is always
  the whole of it; what can be missing is an application's tool run through app_call that no earlier use_ result
  (or hint's result) of the conversation listed: unlisted() masks such a turn and check() refuses it in the loss.
- rebuild (command line): the turns of an sft file written before this change (pilot 4's replay, whose request logs
  were not copied back), from what the conversation shows, with the tools and system text taken from logged requests
  that listed the same tools. Checked against the teacher's conversations, whose requests are logged.

    bench/pilot5_turns.py rebuild IN.jsonl OUT.jsonl GATE_LOG [...]     (the logs only for their lists and texts)
    bench/pilot5_turns.py compare SFT.jsonl GATE_LOG [...]               the rebuild against the logged truth
"""
import difflib
import json
import re
import sys


def names(tools):
    return {t["function"]["name"] for t in tools or []}


def assistant_turns(conv):
    return [i for i, m in enumerate(conv["messages"]) if m.get("role") == "assistant"]


def turn_tools(conv):
    """assistant index -> the tool names its request listed (None when not known)."""
    lists = conv.get("tool_lists") or []
    return {t["at"]: (None if t.get("tools") is None else names(lists[t["tools"]])) for t in conv.get("turns") or []}


APP_CALL = "app_call"   # (the "fixed" form: the one tool that runs an application's tools, osyr/appcall.py)


def listed_before(messages, i):
    """The application tools listed to the model in the tool results before message i (the "fixed" form: use_<app>'s
    answer lists them under data.tools, a result whose hint names another application's tool under tools)."""
    found = set()

    def walk(x):
        if isinstance(x, dict):
            if isinstance(x.get("tools"), list):
                found.update(t["name"] for t in x["tools"] if isinstance(t, dict) and isinstance(t.get("name"), str))
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    for m in messages[:i]:
        if m.get("role") == "tool" and isinstance(m.get("content"), str):
            try:
                walk(json.loads(m["content"]))
            except ValueError:
                continue
    return found


def app_call_tool(call):
    """The application tool an app_call names, as osyr/appcall.py reads it ('notes_find', 'notes.find', or 'find' with
    app 'notes'): the candidates, in its order. [] for a call that is not an app_call or names none."""
    f = call.get("function") or {}
    if f.get("name") != APP_CALL:
        return []
    try:
        args = json.loads(f.get("arguments") or "{}")
    except ValueError:
        return []
    if not isinstance(args, dict):
        return []
    tool, app = args.get("tool") or args.get("name"), args.get("app")
    if not isinstance(tool, str) or not tool:
        return []
    out = [tool, tool.replace(".", "_", 1)]
    if isinstance(app, str) and app:
        out.append(f"{app}_{tool}")
    return list(dict.fromkeys(out))


def unlisted_app_calls(messages, i):
    """The app_calls of assistant message i whose tool no earlier result listed (fixed: the model ran a tool it had not
    been shown; the chat answers USAGE with the application's tools, or the tool runs if the name is right)."""
    have = listed_before(messages, i)
    return [c for c in messages[i].get("tool_calls") or []
            if (c.get("function") or {}).get("name") == APP_CALL and not set(app_call_tool(c)) & have]


def unlisted(conv):
    """The assistant turns with a call of a tool their own request did not list, or (fixed) an app_call of a tool no
    earlier result listed."""
    tt = turn_tools(conv)
    out = []
    for i in assistant_turns(conv):
        have = tt.get(i)
        if have is None:
            continue
        if (any(c["function"]["name"] not in have for c in conv["messages"][i].get("tool_calls") or [])
                or unlisted_app_calls(conv["messages"], i)):
            out.append(i)
    return out


def chat_turns(conv):
    """The assistant turns the chat wrote itself (bench/sft_data.py marks them "chat": under "fixed", the use_ call of
    an application the person named): context, never loss."""
    return sorted(t["at"] for t in conv.get("turns") or [] if t.get("chat"))


def complete(conv):
    """Every assistant turn has its request's tools and system text."""
    tt = {t["at"]: t for t in conv.get("turns") or []}
    return all(i in tt and tt[i].get("tools") is not None and tt[i].get("system") is not None
               for i in assistant_turns(conv))


def segments(conv):
    """The trainer's records of one conversation (see the module's text). conv has "turns" for every assistant turn
    (complete()) and may have "mask_turns"."""
    tt = {t["at"]: t for t in conv["turns"]}
    turns = assistant_turns(conv)
    runs = []
    for i in turns:
        key = (tt[i]["tools"], tt[i]["system"])
        if runs and runs[-1][0] == key:
            runs[-1][1].append(i)
        else:
            runs.append((key, [i]))
    masked = set(conv.get("mask_turns") or [])
    out = []
    skip = {"turns", "tool_lists", "systems", "mask_turns", "tools", "messages"}
    for n, ((li, si), idx) in enumerate(runs):
        msgs = [dict(m) for m in conv["messages"][:idx[-1] + 1]]
        # (the chat sends one system message, first: it becomes that request's text)
        if [k for k, m in enumerate(msgs) if m.get("role") == "system"] != [0]:
            raise ValueError(f"{conv.get('id')}: not one system message at the start")
        msgs[0]["content"] = conv["systems"][si]
        rec = {k: v for k, v in conv.items() if k not in skip}
        rec.update(tools=conv["tool_lists"][li], messages=msgs, part=n, parts=len(runs),
                   mask_turns=sorted({i for i in turns if i < idx[0]} | {i for i in masked if i <= idx[-1]}))
        out.append(rec)
    return out


def check(records):
    """[(id, turn index, tool name)] for every call in the loss whose tool its record does not list; under "fixed",
    also every app_call in the loss whose tool no earlier result of the record listed ("app_call:TOOL")."""
    bad = []
    for r in records:
        have = names(r.get("tools"))
        masked = set(r.get("mask_turns") or [])
        for i, m in enumerate(r["messages"]):
            if m.get("role") != "assistant" or i in masked:
                continue
            for c in m.get("tool_calls") or []:
                if c["function"]["name"] not in have:
                    bad.append((r.get("id"), i, c["function"]["name"]))
            for c in unlisted_app_calls(r["messages"], i):
                bad.append((r.get("id"), i, f"{APP_CALL}:{(app_call_tool(c) or ['?'])[0]}"))
    return bad


# --- rebuild: the turns of an older sft file, from what the conversation shows ---------------------------------------

def app_of(name, apps):
    """The application of one of its own tools (notes_find -> notes), or None."""
    for a in apps:
        if name.startswith(a + "_"):
            return a
    return None


def open_set(tool_names, apps):
    """The applications whose tools a list has (open), from the names."""
    return frozenset(a for a in apps if f"use_{a}" not in tool_names and any(n.startswith(a + "_") for n in tool_names))


def library(logs):
    """From logged requests: open applications -> (tools, system text) of a request with exactly those open; and
    the applications (every use_ tool seen)."""
    lib, apps = {}, set()
    for path in logs:
        with open(path) as f:
            for line in f:
                try:
                    body = json.loads(line)["body"]
                except (ValueError, KeyError):
                    continue
                tl = body.get("tools") or []
                ns = names(tl)
                apps |= {n[4:] for n in ns if n.startswith("use_")}
                sysm = "\n\n".join(m.get("content") or "" for m in body.get("messages", []) if m.get("role") == "system")
                lib.setdefault("pending", []).append((ns, tl, sysm))
    pend = lib.pop("pending", [])
    out = {}
    # (of the requests with the same applications open, the one with the longest descriptions: fit() shortens them
    # when a turn would not fit (sess.compact), and those lists are not what the others were sent)
    for ns, tl, sysm in pend:
        k = open_set(ns, apps)
        if k not in out or len(json.dumps(tl)) > len(json.dumps(out[k][0])):
            out[k] = (tl, sysm)
    # each application's note, as it joins the system text when it opens: what one open adds to none open
    notes = {}
    base = out.get(frozenset())
    for a in apps:
        one = out.get(frozenset({a}))
        if base and one:
            ops = [o for o in difflib.SequenceMatcher(None, base[1], one[1], autojunk=False).get_opcodes()
                   if o[0] != "equal"]
            if len(ops) == 1 and ops[0][0] == "insert":
                notes[a] = one[1][ops[0][3]:ops[0][4]]
    return {"lists": out, "notes": notes}, sorted(apps)


SENT = re.compile(r"\n\n\[sent [^\]\n]*\]$")


def sft_bare(text):
    """A user message without the time the chat adds at its end (bench/sft_data.py bare)."""
    return SENT.sub("", text or "")


HINT_APP = re.compile(r"(?<![\w.])([a-z]+)_\w")


def pilot4_named(text, apps):
    """The applications pilot 4's chat named in a request (agent/apps.py apps_named without the word lists, the rule
    of its runs): a word that is an application's id or its id without the s, without accents, in lower case."""
    import unicodedata
    text = "".join(c for c in unicodedata.normalize("NFD", str(text or "").lower()) if unicodedata.category(c) != "Mn")
    words = set(re.findall(r"\w+", text))
    return {a for a in apps if words & {a, a.rstrip("s")}}


def rebuild_turns(conv, lib, apps, named=pilot4_named):
    """The turns of a conversation without them: the applications open at each assistant turn, from the last
    request's list (what was open at the end), the request (named by it: open from the start; named(text, apps), pilot
    4's rule by default) and the conversation (when each opened: after the turn that called
    its use_ tool or whose result's hint named one of its tools; else from the start, named by the
    request), then the list and system text of a logged request with exactly those open. None if one is missing."""
    final_open = open_set(names(conv.get("tools")), apps)
    msgs = conv["messages"]
    turns = assistant_turns(conv)
    # app -> the first assistant turn index at which it was open (after the opening turn); one the request named is
    # open from the start, even when the model's first call is its use_ tool (that call is then unlisted: masked)
    first = next((m for m in msgs if m.get("role") == "user"), {})
    opened_at = {a: -1 for a in named(sft_bare(first.get("content")), apps) if a in final_open}
    for k, i in enumerate(turns):
        nxt = turns[k + 1] if k + 1 < len(turns) else None
        if nxt is None:
            break
        hit = set()
        for c in msgs[i].get("tool_calls") or []:
            n = c["function"]["name"]
            if n.startswith("use_"):
                hit.add(n[4:])
            elif app_of(n, apps):   # (its tool was listed for this call: open already, from the start if
                opened_at.setdefault(app_of(n, apps), -1)   # nothing opened it before)
        for m in msgs[i + 1:nxt]:
            if m.get("role") == "tool":
                try:
                    hint = json.loads(m.get("content") or "{}").get("hint")
                except (ValueError, AttributeError):
                    hint = None
                if isinstance(hint, str):
                    hit |= {a for a in HINT_APP.findall(hint) if a in apps}
        for a in hit:
            opened_at.setdefault(a, nxt)
    out, lists, systems, lk, sk = [], [], [], {}, {}
    for i in turns:
        now = frozenset(a for a in final_open if opened_at.get(a, -1) <= i)
        if now not in lib["lists"]:
            return None
        tl = lib["lists"][now][0]
        sysm = conv["messages"][0].get("content") or ""
        for a in sorted(final_open - now):
            sysm = sysm.replace(lib["notes"].get(a) or "\0", "", 1)
        kt = json.dumps(tl, sort_keys=True)
        if kt not in lk:
            lk[kt] = len(lists)
            lists.append(tl)
        if sysm not in sk:
            sk[sysm] = len(systems)
            systems.append(sysm)
        out.append({"at": i, "tools": lk[kt], "system": sk[sysm], "rebuilt": True})
    return out, lists, systems


def main(argv):
    if len(argv) >= 4 and argv[1] == "rebuild":
        lib, apps = library(argv[4:])
        n = done = 0
        with open(argv[3], "w") as out:
            for line in open(argv[2]):
                if not line.strip():
                    continue
                c = json.loads(line)
                n += 1
                r = rebuild_turns(c, lib, apps)
                if r is None:
                    c["turns"], c["tool_lists"], c["systems"] = [{"at": i, "tools": None, "system": None}
                                                                 for i in assistant_turns(c)], [], []
                else:
                    c["turns"], c["tool_lists"], c["systems"] = r
                    done += 1
                out.write(json.dumps(c, ensure_ascii=False) + "\n")
        print(f"{n} conversations, {done} rebuilt, {n - done} with an open set no logged request had")
        return 0
    if len(argv) >= 3 and argv[1] == "compare":
        lib, apps = library(argv[3:])
        n = same_t = same_s = missing = 0
        for line in open(argv[2]):
            if not line.strip():
                continue
            c = json.loads(line)
            if not complete(c):
                continue
            n += 1
            r = rebuild_turns(c, lib, apps)
            if r is None:
                missing += 1
                continue
            got, lists, systems = r
            tt = {t["at"]: t for t in c["turns"]}
            # (the whole list, descriptions and order included, as the trainer renders it)
            same_t += all(json.dumps(lists[g["tools"]], sort_keys=True)
                          == json.dumps(c["tool_lists"][tt[g["at"]]["tools"]], sort_keys=True) for g in got)
            same_s += all(systems[g["system"]] == c["systems"][tt[g["at"]]["system"]] for g in got)
        print(f"{n} conversations with logged turns: rebuilt tools (whole lists) equal in {same_t}, system text equal in {same_s}, "
              f"{missing} not rebuilt")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
