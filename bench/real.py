#!/usr/bin/env python3
"""Runs benchmark variants on a real machine, over ssh, with its own osyr-chat and
whatever model that machine's agent is set to ('osyr ai status').

    bench/real.py --host NAME --only FAMILY,... [options]

    --host NAME      the machine, as ssh reaches it (keys only: BatchMode); it logs in as the user
                     of the graphical session, and nothing is done as root
    --only TEXT      only the families whose id contains TEXT (several, with commas: any of them)
    --tasks DIR      the families (default: bench/tasks)
    --variants N     variants per family: the first N of the benchmark's ten that this machine can
                     run (default 3)
    --plan           only say what would be run and what is skipped, and why: no conversation
    --max N          never more than N conversations under this label, the ones already made
                     included (default 40): each one is paid to the machine's provider
    --label NAME     name of the results folder (default: the host's name)
    --out DIR        where results folders go (default: build/bench-real)
    --minutes N      time limit of one conversation (default 5)
    --first-minutes N  time limit of the first conversation of a run, which reads the agent's fixed
                     prompt for the first time (default 15: the VPS's 35B took 5 min for a fresh
                     4.9k-token prompt on 10 Dec 2026, and --minutes 5 failed it; 0 = --minutes)
    --no-shell       without the shell tool (OSYR_SHELL=0)
    --local          the machine's own model instead of the provider its agent is set to (the
                     conversation gets an empty settings folder; the user's settings are not changed)
    --restore FILE   puts the settings back as a results folder's start.json has them, and ends

For each variant it (a) notes the machine's settings, (b) sets the ones the pretend
machine starts from (tests/doubles/laptop.json and the family's setup: brightness,
volume, mute, microphone, Bluetooth on or off), (c) holds the same conversation
with the same driver (bench/driver.py), sampling fixed as in bench/run.py
(OSYR_TEMPERATURE=0, OSYR_SEED), (d) judges it with the same verifier on the
family's own expectations and (e) puts every setting back, also when the
conversation failed. Steps (a) to (e) run on the machine itself
(bench/real_remote.py), so a connection that drops does not leave it half way.

What a real machine cannot be set to is either taken as it is, with the variant
changed to say so (the wifi it is on, the temperature it reads, a battery that is
not there, no paired Bluetooth device), or a reason to skip the variant (files in
the home folder, a second display, a USB microphone, a whole system to
administer). The wifi is never touched. See "Real machine" in
docs/BENCH-TASK-FORMAT.md.

Results: OUT/LABEL/results.jsonl, OUT/LABEL/runs/, OUT/LABEL/start.json (the
settings before anything was touched) and OUT/LABEL/report.md. A run that is
repeated with the same label goes on where it stopped. On the machine, each
label has its own work folder (~/bench-real/runs/LABEL/): a conversation left
there by an earlier call under the same label is taken (the connection
dropped), one under another label never is (10 Dec 2026: a new label silently
took the results of 1 Dec).
"""
import argparse
import copy
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import families  # noqa: E402
import verify  # noqa: E402

SCENARIO = os.path.join(ROOT, "tests", "doubles", "laptop.json")
FOLDER = "bench-real"      # on the machine, under the home folder: the only place written to
SETTINGS = ("brightness", "volume", "muted", "mic_volume", "mic_muted", "bt")
# why a family whose setup has this cannot be run on somebody's real machine
NEEDS = {
    "files": "needs files in the home folder: only a scratch folder is written to",
    "memory": "needs things already remembered (and a remote provider is not sent them)",
    "system": "needs a whole system to administer (services, users, disks): root",
    "box": "needs programs installed in the box",
    "displays": "needs a second display plugged in",
    "wired": "needs a network cable",
    "timers": "needs reminders and timers of its own",
    "drives": "needs a USB stick or an external disk",
}
NO_BATTERY = ("no battery|not have a battery|doesn't have a battery|does not have a battery|without a battery"
              "|battery is not|no tiene bater|sin bater|ninguna bater|no hay bater|no detecta|pas de batterie"
              "|aucune batterie|sans batterie")


# The first conversation of a run reads the agent's fixed prompt fresh (~4.9k tokens; the 35B at 16 tok/s: 5 min)
FIRST_MINUTES = 15


def minutes_for(i, minutes, first_minutes):
    """The time limit of the i-th conversation of this run (0 is the first one, which reads the fixed prompt)."""
    return max(minutes, first_minutes) if i == 0 else minutes


class Skip(Exception):
    pass


LOCAL = [False]     # --local: the machine's own model


def remote(host, what, payload=None, timeout=120):
    """Runs real_remote.py WHAT on the machine. Returns its JSON answer, or raises RuntimeError."""
    p = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=15",
                        host, f"OSYR_REAL_LOCAL={int(LOCAL[0])} python3 -B {FOLDER}/real_remote.py {what}"],
                       input=json.dumps(payload) if payload is not None else None,
                       capture_output=True, text=True, timeout=timeout)
    try:
        return json.loads(p.stdout)
    except ValueError:
        raise RuntimeError(f"ssh {host}, {what}: exit {p.returncode}: {(p.stdout + p.stderr)[-600:]}") from None


def ship(host):
    """bench/driver.py and bench/real_remote.py into the machine's scratch folder."""
    subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", host, f"mkdir -p {FOLDER}"], check=True)
    for name in ("driver.py", "real_remote.py"):
        with open(os.path.join(HERE, name), "rb") as f:
            subprocess.run(["ssh", "-o", "BatchMode=yes", host, f"cat > {FOLDER}/{name}"], stdin=f, check=True)


def pretend_start(scenario):
    """The settings the pretend machine starts with: what every variant is set to first."""
    sysfs = scenario.get("sysfs", {})
    out = {"volume": round(scenario["audio"]["output"]["volume"] * 100), "muted": bool(scenario["audio"]["output"]["muted"]),
           "mic_volume": round(scenario["audio"]["input"]["volume"] * 100), "mic_muted": bool(scenario["audio"]["input"]["muted"]),
           "bt": bool(scenario["bt"]["powered"])}
    for key, value in sysfs.items():
        if key.startswith("class/backlight/") and key.endswith("/brightness"):
            out["brightness"] = round(int(value) * 100 / int(sysfs[key[:-len("brightness")] + "max_brightness"]))
    return out


def slot_of(template):
    """('name', 'key' or None) if the family's setup gives this value as one slot: '{ssid}', '{power.status}'."""
    m = re.fullmatch(r"\{([a-z_][a-z0-9_]*)(?:\.([a-z_][a-z0-9_]*))?\}", str(template))
    return (m.group(1), m.group(2)) if m else None


def fit(fam, n, state, scenario):
    """Variant n of the family as this machine can run it: the variant, with "real": {"baseline": the
    settings it starts from, "notes": what was changed for the real machine, "thermal": bool}.
    Raises Skip with the reason when it cannot."""
    have, real = state["settings"], state["photo"]["machine"]
    plain = families.variant(fam, n)
    setup, raw = plain["setup"], fam["setup"]
    baseline = {k: v for k, v in pretend_start(scenario).items() if k in have}
    pins, notes, literal, drop, thermal, no_battery = {}, [], [], [], False, False
    for key in list(setup.get("machine", {})) + list(setup):
        if key in NEEDS:
            raise Skip(NEEDS[key])
    for key in setup:
        if key not in ("sysfs", "machine"):
            raise Skip(f"needs '{key}' set up")
    said = " ".join(t["user"] for t in plain["turns"])
    if any(re.match(r"net (connected|disconnected)", x) for x in plain["expect"].get("state", [])) \
            and not setup.get("machine", {}).get("wifi", {}).get("connected"):
        raise Skip("it would change the wifi: it is never touched")
    if any(x.startswith(("memory ", "not memory ")) for x in plain["expect"].get("state", [])):
        raise Skip("it is about what the agent remembers, and a remote provider is not sent that")

    def pin(template, value, what):
        """The slot behind a setup value takes the real value (a table slot: the entry that has it)."""
        found = slot_of(template)
        if found is None:
            raise Skip(f"{what} is {value} here and the family fixes another")
        name, key = found
        if key is None:
            pins[name] = value
        else:
            entry = next((e for e in fam["vars"][name] if str(e.get(key)) == value), None)
            if entry is None:
                raise Skip(f"{what} is {value} here: the family has no such case")
            if pins.get(name, entry) != entry:
                raise Skip(f"{what} is {value} here: no case of the family has all of this machine's values")
            pins[name] = entry

    battery = (state.get("power") or {}).get("battery")
    for key, value in setup.get("sysfs", {}).items():
        if key.startswith("class/backlight/") and key.endswith("/brightness"):
            if "brightness" not in have:
                raise Skip("this screen has no backlight to set")
            top = scenario["sysfs"][key[:-len("brightness")] + "max_brightness"]
            baseline["brightness"] = round(int(value) * 100 / int(top))
        elif key.startswith("class/power_supply/"):
            if battery is None:
                no_battery = True
            elif key.endswith("/capacity"):
                pin(raw["sysfs"][key], str(battery.get("percent")), "the battery charge")
            elif key.endswith("/status"):
                pin(raw["sysfs"][key], str(battery.get("status")), "the battery status")
            elif key.endswith("/online"):
                pin(raw["sysfs"][key], "1" if state["power"].get("on_ac") else "0", "the charger")
            else:
                raise Skip(f"needs {key} set, and a battery cannot be set")
        elif key.startswith("class/hwmon/") and key.endswith("_input"):
            thermal = True
        else:
            raise Skip(f"needs {key} set in /sys")
    for key, value in setup.get("machine", {}).items():
        if key == "wifi":
            if set(value) != {"connected"} or not value["connected"]:
                raise Skip("the wifi would have to be disconnected or changed: it is never touched")
            if not have.get("wifi"):
                raise Skip("the wifi is not connected")
            if slot_of(raw["machine"]["wifi"]["connected"]):
                pin(raw["machine"]["wifi"]["connected"], have["wifi"], "the wifi")
            else:
                literal.append((value["connected"], have["wifi"]))
            notes.append(f"the wifi is the real one ({have['wifi']})")
        elif key == "audio":
            wanted = [d.get("description") for d in value.get("inputs", [])]
            if set(value) - {"input", "inputs"} or len(wanted) != 1:
                raise Skip("needs sound devices this machine does not have")
            mic = (real.get("audio", {}).get("input") or {}).get("device")
            mine = next((d.get("description") for d in real.get("audio", {}).get("inputs", []) if d.get("name") == mic), None)
            if mine != wanted[0]:
                raise Skip(f"needs that microphone plugged in ({wanted[0]})")
        elif key == "bt":
            names = [d.get("name", "") for d in value.get("devices", []) if d.get("paired") or d.get("connected")]
            known = {d.get("name"): d for d in real.get("bt", {}).get("devices", [])}
            if set(value) != {"devices"} or "bt" not in have:
                raise Skip("needs another Bluetooth adapter state")
            if all(d["name"] in known and bool(known[d["name"]].get("connected")) == bool(d.get("connected"))
                   for d in value["devices"] if d.get("name") in names):
                continue
            kept = [x for x in plain["expect"].get("state", []) if not any(nm and nm in x for nm in names)]
            if any(nm and nm in said for nm in names) or "bt off" not in kept:
                raise Skip("needs a paired Bluetooth device in range")
            drop = names       # the family turns Bluetooth itself off: run without the device
            notes.append("no paired Bluetooth device here: the lines about it are not checked")
        else:
            raise Skip(NEEDS.get(key, f"needs '{key}' of the pretend machine set up"))
    v = families.variant(fam, n, pins or None)
    expect = v["expect"]
    for old, new in literal:
        expect["state"] = [x.replace(old, new) for x in expect.get("state", [])]
    if drop:
        expect["state"] = [x for x in expect.get("state", []) if not any(nm and nm in x for nm in drop)]
    if no_battery:
        expect["answer"] = [f"mentions {NO_BATTERY}"]
        notes.append("no battery fitted: the answer has to say so (its wording is read by hand too)")
    if thermal:
        notes.append("the temperature is the real one: the answer has to give the reading the command returned")
    if any(not re.fullmatch(r"(volume|brightness|muted|mic volume|mic muted) (==|>=|<=) \w+|bt (on|off)|net connected .+|unchanged",
                            part.strip()) for x in expect.get("state", []) for part in x.split(" or ")):
        raise Skip("its expectations read something this mode does not photograph")
    v["real"] = {"baseline": baseline, "notes": notes, "thermal": thermal, "plain_vars": plain["vars"]}
    return v


def after_run(variant, result, state):
    """What can only be said once the conversation is over: the temperature the agent was given."""
    if not variant["real"].get("thermal"):
        return
    seen = []
    for m in result.get("messages", []):
        if m.get("role") == "tool":
            try:
                t = (json.loads(m.get("content") or "{}").get("data") or {}).get("temp_c")
            except (ValueError, AttributeError):
                t = None
            if t is not None:
                seen.append(str(round(t)))
    if not seen:
        seen = [str(round((state.get("thermal") or {}).get("temp_c", -1)))]
    variant["expect"]["answer"] = [f"mentions {'|'.join(sorted(set(seen)))}"]
    variant["real"]["notes"].append(f"temperature read: {', '.join(seen)} °C")


def show(s):
    return ", ".join(f"{k} {s[k]}" for k in SETTINGS + ("wifi",) if k in s)


def write_report(out, label, state, skipped, end):
    rows = []
    path = os.path.join(out, "results.jsonl")
    if os.path.exists(path):
        with open(path) as f:
            rows = [json.loads(x) for x in f if x.strip()]
    ai = state.get("ai", {})
    lines = [f"# Real machine run: {label}", "",
             f"{time.strftime('%Y-%m-%d %H:%M')} · model {ai.get('model')} at {ai.get('name')} "
             f"({'local' if ai.get('local') else 'remote'}) · {len(rows)} conversations", "",
             f"Settings at the start: {show(state['settings'])}", "",
             f"Settings at the end: {show(end) if end else 'not read'}", "",
             "| Family | Run | Pass | Failed |", "| --- | --- | --- | --- |"]
    failed = [r for r in rows if r.get("error")]   # the session or the checker failed: apart, never a fail
    rows = [r for r in rows if not r.get("error")]
    for fam in sorted({r["family"] for r in rows}):
        mine = [r for r in rows if r["family"] == fam]
        bad = "; ".join(f"#{r['n']}: {r['failed'][0]}" for r in mine if not r["pass"])
        lines.append(f"| {fam} | {len(mine)} | {sum(r['pass'] for r in mine)} | {bad} |")
    if failed:
        lines += ["", f"Errors: {len(failed)} (the session or the checker failed, not counted above):", ""] + [
            f"- {r['id']}: {str(r['error'])[-200:]}" for r in failed]
    notes = sorted({(r["family"], n) for r in rows for n in r.get("notes", []) if not n.startswith("temperature read")})
    if notes:
        lines += ["", "Changed for the real machine:", ""] + [f"- {f}: {n}" for f, n in notes]
    if skipped:
        lines += ["", "Skipped:", ""] + [f"- {name}: {why}" for name, why in skipped]
    with open(os.path.join(out, "report.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--host", required=True)
    ap.add_argument("--tasks", default=os.path.join(HERE, "tasks"))
    ap.add_argument("--only", default="")
    ap.add_argument("--variants", type=int, default=3)
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--max", type=int, default=40)
    ap.add_argument("--label")
    ap.add_argument("--out", default=os.path.join(ROOT, "build", "bench-real"))
    ap.add_argument("--minutes", type=float, default=5)
    ap.add_argument("--first-minutes", type=float, default=FIRST_MINUTES)
    ap.add_argument("--no-shell", action="store_true")
    ap.add_argument("--restore")
    ap.add_argument("--local", action="store_true")
    opts = ap.parse_args()
    LOCAL[0] = opts.local
    ship(opts.host)
    if opts.restore:
        with open(opts.restore) as f:
            got = remote(opts.host, "restore", json.load(f))
        print(f"now: {show(got['end'])}" + (f"; NOT put back: {got['not_restored']}" if got["not_restored"] else ""))
        return 1 if got["not_restored"] else 0
    with open(SCENARIO) as f:
        scenario = json.load(f)
    state = remote(opts.host, "state")
    ai = state.get("ai", {})
    print(f"{opts.host}: model {ai.get('model')} at {ai.get('name')}; {show(state['settings'])}", flush=True)

    fams = [f for f in families.load_all(opts.tasks) if any(t in f["id"] for t in opts.only.split(","))]
    plan, skipped = [], []
    for fam in fams:
        if "write" in fam["needs"] or "server" in fam["needs"]:
            skipped.append((fam["id"], "needs the write tools or a second model"))
            continue
        mine, why = [], {}
        for n in range(families.BENCH_VARIANTS):
            try:
                mine.append(fit(fam, n, state, scenario))
            except Skip as e:
                why.setdefault(str(e), []).append(n)
        plan += mine[:opts.variants]
        for reason, ns in why.items():
            skipped.append((fam["id"] if len(ns) == families.BENCH_VARIANTS else
                            f"{fam['id']} ({', '.join('#' + str(n) for n in ns)})", reason))
    out = os.path.join(opts.out, opts.label or opts.host)
    results = os.path.join(out, "results.jsonl")
    done = set()
    if os.path.exists(results):
        with open(results) as f:
            done = {json.loads(x)["id"] for x in f if x.strip()}
    todo = [v for v in plan if v["id"] not in done]
    print(f"{len(fams)} families: {len(todo)} variants to run" + (f" ({len(done)} conversations already made)" if done else ""))
    for name, why in skipped:
        print(f"  skipped {name}: {why}")
    if opts.plan:
        for v in todo:
            print(f"  {v['id']} ({v['lang']}{' voice' if v['mode'] == 'voice' else ''}): start {v['real']['baseline']}"
                  + "".join(f"; {n}" for n in v["real"]["notes"]) + f"\n      {v['turns'][0]['user']}\n      {v['expect']}")
        return 0
    os.makedirs(os.path.join(out, "runs"), exist_ok=True)
    if opts.local and todo:
        # once: the fixed prompt saved, so that each chat restores it instead of taking minutes
        got = remote(opts.host, "warm", timeout=4000)
        print(f"local model's fixed prompt: {'saved' if got.get('saved') else 'NOT saved: ' + str(got.get('error'))}"
              f" ({got.get('seconds')} s)", flush=True)
    if not os.path.exists(os.path.join(out, "start.json")):
        with open(os.path.join(out, "start.json"), "w") as f:
            json.dump(state["settings"], f)
    made, end = len(done), None
    try:
        for i, v in enumerate(todo):
            if made >= opts.max:
                print(f"stopped: {made} conversations under this label, the limit (--max)")
                break
            minutes = minutes_for(i, opts.minutes, opts.first_minutes)
            job = {"variant": v, "baseline": v["real"]["baseline"], "run": 0, "shell": 0 if opts.no_shell else 1,
                   "write": 0, "timeout": minutes * 60, "label": opts.label or opts.host}
            try:
                res = remote(opts.host, "run", job, timeout=minutes * 60 + 180)
            except (RuntimeError, subprocess.TimeoutExpired) as e:
                print(f"[{i + 1}/{len(todo)}] {v['id']}: no answer from the machine ({e}); stopping", flush=True)
                break
            end = res.get("end")
            if res.get("not_restored"):
                print(f"NOT PUT BACK after {v['id']}: {res['not_restored']} (now: {show(end)}); stopping", flush=True)
                break
            if not res.get("messages") and res.get("error"):
                print(f"[{i + 1}/{len(todo)}] {v['id']}: not run: {res['error']}", flush=True)
                continue
            made += 1
            after_run(v, res, state)
            verdict = verify.verify(v, res)
            with open(os.path.join(out, "runs", v["id"].replace("#", "-") + "-run0.json"), "w") as f:
                json.dump({"variant": v, "result": res, "verdict": verdict}, f, ensure_ascii=False, indent=1)
            row = {"id": v["id"], "family": v["family"], "n": v["n"], "run": 0, "lang": v["lang"], "mode": v["mode"],
                   "category": v["category"], "level": v["level"], "split": v["split"], "notes": v["real"]["notes"],
                   "measure_only": v.get("measure_only", False),
                   **{k: verdict[k] for k in ("pass", "failed", "handover", "calls", "asked", "seconds")},
                   # (the session or the checker failed: not the model's fail; report.py leaves it out of the scores)
                   **({"error": verdict["error"]} if verdict.get("error") else {})}
            with open(results, "a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(f"[{i + 1}/{len(todo)}] {'ERROR' if verdict.get('error') else 'pass' if verdict['pass'] else 'FAIL'} "
                  f"{v['id']} ({v['lang']}"
                  f"{' voice' if v['mode'] == 'voice' else ''}, {verdict['seconds']} s"
                  f"{', the result left on the machine by an earlier call' if res.get('reused') else ''})"
                  + ("" if verdict["pass"] else f": {verdict['failed'][0]}"), flush=True)
    finally:
        # whatever happened, the machine is left as it was found the first time this label ran
        with open(os.path.join(out, "start.json")) as f:
            start = json.load(f)
        try:
            got = remote(opts.host, "restore", start)
            end = got["end"]
            print(f"start: {show(start)}\nend:   {show(end)}"
                  + (f"\nNOT PUT BACK: {got['not_restored']}" if got["not_restored"] else "\nevery setting is as it was"))
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            print(f"the settings could not be checked at the end: {e}")
    print("\n" + write_report(out, opts.label or opts.host, dict(state, settings=start), skipped, end))
    return 0


if __name__ == "__main__":
    sys.exit(main())
