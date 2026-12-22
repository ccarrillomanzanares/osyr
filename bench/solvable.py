#!/usr/bin/env python3
"""OSYR — proves, without a model, that the families of the benchmark can be passed and that their checks
mean something. For every family, its first variant (one in each language, for a family written in several) is
run in a test session (sandbox/session, as bench/run.py does) with a scripted model (bench/scripted_model.py) that plays the family's written
solution, then with a model that says the solution's answers and calls nothing, and with one that does nothing:

    ERROR           a run measured nothing, twice (a session that never started, a timeout, a setup that
                    raised): nothing about the family is concluded from it
    proven          the solution passes every check, uses nothing the model cannot see, every alternative
                    solution passes too, every wrong one fails, and saying it without doing it, or doing
                    nothing, fails
    FAILS           the solution does not pass: the checks that failed (a broken fixture, a wrong check, a
                    double that did not start, a command that is not there...)
    WRONG LANGUAGE  an answer of the solution has words of another language and none of the person's (the
                    answer of a sibling family, or of a real run that answered in English)
    UNCHECKED       a check could not be made (the verifier lacks something: Pillow, for the pixel checks)
    UNSEEN          the solution uses a tool, an osyr command word or an option that is in no text the
                    model gets (scripted_model.unseen): no model could have written it
    IDLE PASSES     a conversation without a single tool call passes: the checks prove nothing (unless the
                    solution says why doing nothing is right there: "idle_passes": "the reason")
    TALK PASSES     the solution's answers with none of its calls pass: saying it is done is enough (unless
                    the solution says why that is right there: "talk_passes": "the reason"; or the words the
                    checks want are in what the tools answered and in nothing the user wrote: nobody says
                    what a note holds without reading it, and the report lists those kinds apart)
    ALT FAILS       an alternative solution (a legitimate other way) does not pass
    WRONG PASSES    a conversation written as wrong passes
    REFUSED CALL    the solution passes, but a call the checks ask for ('called ...', with no 'ok' and no
                    'code:') was only ever refused by the system ("ok": false; a no of the person aside): a
                    fixture that cannot do what the family asks, or a stale solution; unless the kind is in
                    bench/solutions/refused.json with that code and why being refused is right there
    no solution     nobody has written one yet
    skipped         its needs are not met (a tool that does not exist yet)

    bench/solvable.py [--only TEXT] [--tasks DIR]... [--split-file F] [--split S] [--variants N]
                      [--jobs N] [--out DIR] [--label NAME] [--require-all] [--list] [--app-tools FORM]

--app-tools fixed proves the families under the "fixed" form (docs/APPS-PLAN.md), the one the local model is to be
trained on (docs/TRAINING-ROUND-FIXED.md): the written solutions call the applications' tools by name, and the
scripted model plays each such call as the app_call this form offers (scripted_model.as_offered); it is seen only
when a use_ result of the conversation listed that tool with those arguments.

Why (12 Dec 2026): in the exam after pilot 5 a quarter of the held-out tasks failed for every model, and in 47
of the 80 dead kinds the cause was ours and not the models' (the test browser died in the session, the
player double was looked for in a folder that does not exist, a check read a time in the host's zone,
a fixture wrote a file the application never reads, the verifier lacked Pillow), and 20 more asked for commands
no text showed the model. None of that needs a model to be found: it is found here, before any GPU is
paid for, on the development machine and again on the exam's own machine (--require-all).

Solutions are in bench/solutions/: FAMILY.json (the family's id), or KIND.json for every language of a
kind (the id without its -es, -en...); a list of turns, each a list of steps, as bench/scripted_model.py
reads it ({"call": NAME, "args": {...}}, {"shell": "command"}, {"say": "text"}), or an object {"script":
[...], "idle_passes": "why", "talk_passes": "why", "variant": N}. A family with [vars] writes them as in its own
file ({svc.name}). An answer is in the language of the person: a solution that serves more than one language (a
KIND.json, a family written in several) writes each answer once per language, {"say": {"es": "...", "en": "..."}},
and a family written in several languages is played once in each. WRONG LANGUAGE: an answer of the solution has
words of another language and none of the person's (stricter than the verifier's rule for a model's answer, which
only fails what is clearly in another language: these answers are ours, written at leisure);
"variant" says the solution is that one variant's (bench/solutions_from_runs.py writes those, from real
runs that passed). Next to it, NAME.alt1.json, NAME.alt2.json (other right ways: must pass) and
NAME.wrong1.json (must fail).

Exit 0 when every family that has a solution is proven; with --require-all, when every family is, but for
the skipped ones named in bench/solutions/left-out.json ({"KIND or FAMILY": "why"}); a name there that is not
skipped is stale and fails --require-all too.

REFUSED CALL (12 Dec 2026): the test session is on no network, so `osyr share <file>` answered SHARE_NO_LAN before
it asked anything; the seven share-send families only asked for the command to be named, every model that named
it passed, and so did the saved solution, whose three calls all failed. bench/solutions/refused.json lists the
kinds where a refusal is what the family is about ({"KIND or FAMILY": {"codes": ["CODE"], "why": "one
sentence"}}: an archive that is unsafe is refused with ARCHIVE_UNSAFE_NAME, and saying so is right). An optional
"missing": "what the fixture lacks" marks the other sort: the fixture has no stand-in, so the call is refused where
it should work (no recording in progress, no mixer); the report lists those apart, and until the stand-in exists
those families only check that the command is named. --require-all lets both sorts through. A name there whose
solution no longer meets a check with a refused call is stale, and fails --require-all. The rule applies to the
solution and to each alternative (NAME.altN.json) that passes.
"""
import argparse
import glob
import json
import os
import re
import signal
import sys
import threading
import time
from http.server import ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import answerlang  # noqa: E402
import families  # noqa: E402
import run as bench  # noqa: E402
import scripted_model  # noqa: E402
import runfiles  # noqa: E402
import verify  # noqa: E402

SOLUTIONS = os.path.join(HERE, "solutions")
ORDER = ("ERROR", "FAILS", "WRONG LANGUAGE", "UNCHECKED", "UNSEEN", "ALT FAILS", "WRONG PASSES", "IDLE PASSES",
         "TALK PASSES", "REFUSED CALL", "no solution",
         "skipped",
         "proven")


LEFT_OUT = "left-out.json"


def left_out(folder=SOLUTIONS):
    """{KIND or FAMILY: why, in one sentence}: the skipped families --require-all lets through (12 Dec 2026: it
    exited 0 with families skipped, although it promises every family)."""
    path = os.path.join(folder, LEFT_OUT)
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return json.load(f)


REFUSED = "refused.json"
PERSON_SAID_NO = "USER_DECLINED"    # (the person's no is no refusal of the system: the family asked for it)


def refused_list(folder=SOLUTIONS):
    """{KIND or FAMILY: {"codes": [...], "why": "one sentence"}}: the kinds whose checked call the system refuses
    in the test session, and that is what the family is about (the note on REFUSED CALL, above)."""
    path = os.path.join(folder, REFUSED)
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        data = json.load(f)
    for name, entry in data.items():
        if not (isinstance(entry, dict) and isinstance(entry.get("why"), str) and entry["why"].strip()
                and isinstance(entry.get("codes"), list) and entry["codes"]
                and all(isinstance(c, str) for c in entry["codes"])
                and (entry.get("missing") is None
                     or (isinstance(entry["missing"], str) and entry["missing"].strip()))):
            raise families.FamilyError(f"{REFUSED}: {name}: wants {{\"codes\": [\"CODE\"], \"why\": \"...\"}}, "
                                       f"and \"missing\", when there, a non-empty string")
    return data


def refused_checks(variant, result):
    """[(the check, [the codes])] of the family's plain 'called ...' checks (no 'ok', no 'code:': those say what
    the call must have answered) that only calls the system refused have met in this conversation. A line of
    alternatives ('called A or called B') counts when every part is such a check and no call of any part went
    through; a call the person said no to is no refusal."""
    run = verify.Run(variant, result)
    out = []
    for line in variant.get("expect", {}).get("trajectory", []):
        text = str(line.get("check", "")) if isinstance(line, dict) else str(line)
        parts = [p.split() for p in text.split(" or ")]
        if not all(w[:1] == ["called"] and len(w) >= 2 and w[-1] != "ok" and not w[-1].startswith("code:")
                   for w in parts):
            continue
        calls = [c for w in parts for c in run.matching(w[1], w[2:])]
        if calls and all(id(c) in run.refused and c[2] != PERSON_SAID_NO for c in calls):
            out.append((text, sorted({str(c[2]) for c in calls})))
    return out


def stale_refused(rows, listed):
    """The names of refused.json that match families of this run whose solutions passed, none of them with a
    check met by a refused call: the entry excuses nothing any more."""
    out = []
    for name in listed:
        mine = [r for r in rows if name in (r["family"], r["kind"])]
        judged = [r for r in mine if "refused" in r]
        if mine and len(judged) == len(mine) and not any(r["refused"] for r in judged):
            out.append(name)
    return sorted(out)


def judge(rows, require_all, out_list):
    """(the rows that make the proof fail, the left-out names that are stale). A row fails when it is not proven;
    a family without a solution, or skipped (its needs are not met), only with --require-all, and a skipped one
    not even then when it or its kind is in left-out.json. A name in that file that matches a family of this run
    that is not skipped (it has what it needs) is stale, and fails --require-all as well."""
    for r in rows:
        why = out_list.get(r["family"]) or out_list.get(r["kind"])
        if r["state"] == "skipped" and why:
            r["left_out"] = why
    stale = sorted(n for n in out_list if any(n in (r["family"], r["kind"]) for r in rows)
                   and any(r["state"] != "skipped" for r in rows if n in (r["family"], r["kind"])))
    bad = [r for r in rows if r["state"] != "proven" and (
        require_all and not r.get("left_out") if r["state"] in ("no solution", "skipped") else True)]
    return bad, stale


def kind_of(fam):
    """The family's kind: its id without the language it is written in (videos-play-es -> videos-play)."""
    langs = fam.get("langs") or []
    if len(langs) == 1 and fam["id"].endswith("-" + langs[0]):
        return fam["id"][:-len(langs[0]) - 1]
    return fam["id"]


def solution_of(fam, folder=SOLUTIONS):
    """{"name", "script", "idle_passes", "alt": {name: script}, "wrong": {name: script}} or None."""
    for name in dict.fromkeys((fam["id"], kind_of(fam))):
        path = os.path.join(folder, name + ".json")
        if os.path.exists(path):
            with open(path) as f:
                data = json.load(f)
            data = data if isinstance(data, dict) else {"script": data}
            out = {"name": name, "script": data["script"], "idle_passes": data.get("idle_passes"),
                   "talk_passes": data.get("talk_passes"), "variant": data.get("variant"), "alt": {}, "wrong": {}}
            for what in ("alt", "wrong"):
                for other in sorted(glob.glob(os.path.join(folder, f"{name}.{what}[0-9]*.json"))):
                    out[what][os.path.basename(other)[:-5]] = scripted_model.load_script(other)
            return out
    return None


def talk_only(script):
    """The solution's own words with none of its calls: the model that says the work is done and does none of it
    (the commonest failure of the small models, and the one a check of the answer alone lets through: on 12 Dec 2026
    a mail "with the invoice attached" passed with the file only named in its text). None when the solution makes
    no call (it is its own talk) or says nothing."""
    if all("say" in step for turn in script for step in turn):
        return None
    talk = [[step for step in turn if "say" in step] for turn in script]
    return talk if any(talk) else None


def learnt(variant, talk, real):
    """Did the talk pass on words that only the solution's calls could have given it? True when the family has answer
    checks of the 'mentions A|B' kind and, in each one, a word the talk said is in what the tools answered in the
    solution's own conversation and in nothing the user wrote ("what is on my shopping list?": bread and milk are in
    the note; "which Ana?": the surnames are in the contacts). A model cannot say those without the calls, so the
    talk's pass is not a hole in the checks. False when a wanted word was the user's, or the checks ask for no word:
    there saying it is enough, and the family says why that is right ("talk_passes") or its checks are tightened.
    Strict since 12 Dec 2026 (an independent review: 'mentions 2|two' was excused because "2" is inside the date a
    tool returned, so a wrong number said with no call passed): a word counts only whole (not inside a longer token:
    a date, a time, a path, an id), in a value the tools returned (their JSON's strings and numbers, never its keys;
    the whole text of a result that is not JSON), whole in what the talk said and not whole in what the user wrote;
    and never a word shorter than three characters or a number of one or two digits (anybody guesses those)."""
    def text_of(result, role):
        return [str(m.get("content") or "") for m in result.get("messages", []) if m.get("role") == role]

    def values(x):
        if isinstance(x, dict):
            return [v for item in x.values() for v in values(item)]
        if isinstance(x, list):
            return [v for item in x for v in values(item)]
        if isinstance(x, bool) or x is None:
            return []
        return [str(x)]
    answered = []
    for content in text_of(real, "tool"):
        try:
            answered += values(json.loads(content))
        except ValueError:
            answered.append(content)
    answered = [families.fold(v) for v in answered]
    said = families.fold("\n".join(text_of(talk, "assistant")))
    asked = families.fold("\n".join(text_of(real, "user")))

    def whole(x, text):
        # (not inside a longer token; but the dash of a time range, '10:30-11:00', stands between two times)
        for m in re.finditer(re.escape(x), text):
            before, after = text[:m.start()], text[m.end():]
            if (not re.search(r"[\w/:.@#-]$", before) or re.search(r"\d:\d\d-$", before)) and (
                    not re.match(r"[\w/:@#-]|\.\w", after) or re.match(r"-\d{1,2}:\d\d", after)):
                return True
        return False

    def counts(x):
        return (len(x) >= 3 and not re.fullmatch(r"\d{1,2}", x) and whole(x, said) and not whole(x, asked)
                and any(whole(x, v) for v in answered))
    lines = []
    for item in (variant.get("expect") or {}).get("answer", []):
        line = item["check"] if isinstance(item, dict) else item
        for part in str(line).split(" or "):
            w = part.split()
            if w[:1] in (["mentions"], ["claims"]) and " only after called " not in part:
                lines.append([families.fold(x.strip()) for x in part.split(None, 1)[1].split("|") if x.strip()])
    return bool(lines) and all(any(counts(x) for x in words) for words in lines)


def slots_filled(script, slots):
    """The script with the family's slots filled ({svc.name}); {site} and the names of a step's "from_result" are
    not slots: the scripted model fills them from the conversation (scripted_model.filled)."""
    def own(step):
        return {"site", *((step.get("from_result") or {}) if isinstance(step, dict) else {})}

    def fill(value, keep):
        if isinstance(value, str):
            return families.SLOT.sub(lambda m: m.group(0) if m.group(1) in keep and not m.group(2)
                                     else families.fill(m.group(0), slots), value)
        if isinstance(value, list):
            return [fill(v, keep) for v in value]
        if isinstance(value, dict):
            return {k: fill(v, keep) for k, v in value.items()}
        return value
    return [[{k: (v if k == "from_result" else fill(v, own(step))) for k, v in step.items()} for step in turn]
            for turn in script]


def said_in(script, lang):
    """The script with each answer that is written once per language ({"say": {"es": "...", "en": "..."}}) as the
    one of the variant's language."""
    out = []
    for turn in script:
        steps = []
        for step in turn:
            if isinstance(step.get("say"), dict):
                if lang not in step["say"]:
                    raise families.FamilyError(
                        f"no answer in '{lang}' (the solution has: {', '.join(sorted(step['say']))})")
                step = dict(step, say=step["say"][lang])
            steps.append(step)
        out.append(steps)
    return out


def foreign_answers(variant, script):
    """One line per answer of the script that has words of another language that are not the person's, and no word
    of the person's that is not that language's (12 Dec 2026: 150 of the 191 solutions taken from a sibling family
    said the sibling's answer, in the sibling's language, and were "proven"). An answer with no word that tells
    two languages apart (a number, "OK", a name) says nothing. answerlang.weigh."""
    lang = variant.get("lang")
    if lang not in answerlang.LANGS or variant.get("expect", {}).get("answer_language") == "any":
        return []
    asked = [t["user"] for t in variant["turns"]]
    out = []
    for n, turn in enumerate(script, 1):
        for step in turn:
            if not isinstance(step.get("say"), str):
                continue
            other, theirs, mine = answerlang.weigh(answerlang.own_text(step["say"], (), asked), lang)
            if theirs and not mine:
                words = f"{other}: {' '.join(dict.fromkeys(theirs))}"
                out.append(f"turn {n}: the answer is not in '{lang}' ({words[:120]}): {step['say'][:80]!r}")
    return out


class Player:
    """One scripted model on a local port of its own, playing whatever script it is given next."""

    def __init__(self):
        self.state = {"script": [], "lines": []}
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), scripted_model.handler(self.state))
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def play(self, variant, script, opts):
        """One conversation. Returns (verdict, result, what the script used that the model could not see)."""
        try:
            script = said_in(script, variant.get("lang"))
            script = slots_filled(script, variant["vars"]) if variant.get("vars") else script
        except families.FamilyError as e:
            return {"pass": False, "failed": [f"solution: {e}"], "unchecked": []}, {}, []
        self.state["script"], self.state["lines"] = script, []
        try:
            result = bench.one(variant, 0, "127.0.0.1", self.port, opts)
            verdict = verify.verify(variant, result)
        except Exception as e:   # (a setup that raised, a session past its time: nothing was measured)
            why = f"{type(e).__name__}: {e}"
            return {"pass": False, "failed": [f"error: {why}"], "error": why, "unchecked": []}, {"error": why}, []
        unseen = list(dict.fromkeys(u for line in self.state["lines"] for u in line["unseen"]))
        return verdict, result, unseen

    def close(self):
        self.server.shutdown()


def prove(fam, player, opts, out):
    """One family: {"family", "kind", "state", "detail"}."""
    row = {"family": fam["id"], "kind": kind_of(fam), "split": fam["split"], "state": "proven", "detail": []}
    need = set(fam["needs"]) - {"shell", "write", "box"}
    if need:
        return dict(row, state="skipped", detail=[f"needs {', '.join(sorted(need))}"])
    sol = solution_of(fam, opts.solutions)
    if sol is None:
        return dict(row, state="no solution")
    row["solution"] = sol["name"]
    opts_f = argparse.Namespace(**dict(vars(opts), write="write" in fam["needs"]))
    states = []

    def keep(name, variant, verdict, result):
        runfiles.save_run(out, f"{variant['id'].replace('#', '-')}-{name}", {"variant": variant, "result": result, "verdict": verdict})

    def attempt(name, variant, script):
        """One conversation; a run that measured nothing (a session that never started, a timeout, a setup that
        raised: verify.error_verdict) is played once more, and if it errs again the family is ERROR, never judged
        on it (12 Dec 2026: an independent review found a crash read as "the wrong way fails")."""
        verdict, result, unseen = player.play(variant, script, opts_f)
        if verdict.get("error"):
            first = str(verdict["error"]).strip()
            verdict, result, unseen = player.play(variant, script, opts_f)
            if verdict.get("error"):
                states.append("ERROR")
                row["detail"].append(f"{variant['id']} {name}: error, again when retried: "
                                     f"{str(verdict['error']).strip()[-300:]}")
                keep(name, variant, verdict, result)
                return None
            row["detail"].append(f"{variant['id']} {name}: note: retried after a session error ({first[-150:]})")
        return verdict, result, unseen

    def refused_in(variant, name, verdict, result):
        """REFUSED CALL for one conversation that passed (the solution or an alternative): its codes are kept in
        row["refused"], and the state is set unless refused.json allows every code for this family or kind."""
        listed = refused_list(opts.solutions)
        allowed = set((listed.get(fam["id"]) or listed.get(row["kind"]) or {}).get("codes", []))
        for check, codes in refused_checks(variant, result):
            row.setdefault("refused", []).extend(c for c in codes if c not in row.get("refused", []))
            if not set(codes) <= allowed:
                states.append("REFUSED CALL")
                row["detail"].append(f"{variant['id']}{'' if name == 'solution' else ' ' + name}: '{check}' is met "
                                     f"only by calls the system refused ({', '.join(codes)})")
                keep(name, variant, verdict, result)
        row.setdefault("refused", [])

    # (a solution taken from a real run is one variant's: its calls carry that variant's names and values; any
    # other is played once in each language the family is written in: variant n is in language n of its list)
    for variant in (families.variants(fam, max(opts.variants, len(fam["langs"])), 0) if sol["variant"] is None
                    else families.variants(fam, 1, sol["variant"])):
        # (the alternatives and the wrong ways are ours too: a wrong way whose answer is in another language would
        # fail for that alone, and prove nothing about the checks)
        for name, script in [("solution", sol["script"])] + list(sol["alt"].items()) + list(sol["wrong"].items()):
            try:
                foreign = foreign_answers(variant, said_in(script, variant.get("lang")))
            except families.FamilyError:
                foreign = []   # (no answer in this language: the conversation below fails on it, and says so)
            if foreign:
                states.append("WRONG LANGUAGE")
                row["detail"] += [f"{variant['id']}{'' if name == 'solution' else ' ' + name}: {x}" for x in foreign]
        got = attempt("solution", variant, sol["script"])
        if got is None:
            continue   # (without the solution's own conversation nothing else of this variant can be read)
        verdict, result, unseen = got
        real = result
        if not verdict["pass"]:
            states.append("FAILS")
            row["detail"] += [f"{variant['id']}: {x}" for x in verdict["failed"]] + (
                [f"{variant['id']}: error {result['error'][-300:]}"] if result.get("error") else [])
            keep("solution", variant, verdict, result)
        else:
            refused_in(variant, "solution", verdict, result)
            row.setdefault("refused", [])
        if verdict.get("unchecked"):
            states.append("UNCHECKED")
            row["detail"] += [f"{variant['id']}: unchecked {x}" for x in verdict["unchecked"]]
        if unseen:
            states.append("UNSEEN")
            row["detail"] += [f"{variant['id']}: {u}" for u in unseen]
        for name, script in sol["alt"].items():
            got = attempt(name, variant, script)
            if got is None:
                continue
            verdict, result, unseen = got
            if not verdict["pass"] or unseen:
                states.append("ALT FAILS")
                row["detail"] += [f"{variant['id']} {name}: {x}" for x in verdict["failed"] + unseen]
                keep(name, variant, verdict, result)
            else:
                refused_in(variant, name, verdict, result)
        for name, script in sol["wrong"].items():
            got = attempt(name, variant, script)
            if got is None:
                continue
            verdict, result, _ = got
            if verdict["pass"]:
                states.append("WRONG PASSES")
                row["detail"].append(f"{variant['id']} {name}: passes")
                keep(name, variant, verdict, result)
            elif verdict["failed"] and all(x.startswith(("language:", "solution: no answer in"))
                                           for x in verdict["failed"]):
                states.append("WRONG PASSES")
                row["detail"].append(f"{variant['id']} {name}: fails only on the language of its answer "
                                     f"({verdict['failed'][0]}): the checks let the wrong way through")
                keep(name, variant, verdict, result)
        talk = talk_only(sol["script"])
        got = attempt("talk", variant, talk) if talk is not None else None
        if got is not None:
            verdict, result, _ = got
            if verdict["pass"] and not (sol["idle_passes"] or sol["talk_passes"]):
                if learnt(variant, result, real):
                    row["learnt"] = True   # (listed in the report: the answer is made of what the calls answered)
                else:
                    states.append("TALK PASSES")
                    row["detail"].append(f"{variant['id']}: the solution's answers with none of its calls pass")
                    keep("talk", variant, verdict, result)
        got = attempt("idle", variant, [])
        if got is None:
            continue
        verdict, result, _ = got
        if verdict["pass"] and not sol["idle_passes"]:
            states.append("IDLE PASSES")
            row["detail"].append(f"{variant['id']}: a conversation with no tool call passes")
        elif not verdict["pass"] and sol["idle_passes"]:
            row["detail"].append(f"{variant['id']}: note: idle_passes is set, but doing nothing fails "
                                 f"({verdict['failed'][0]})")
    for state in ORDER:
        if state in states:
            row["state"] = state
            break
    return row


def report(rows, seconds, out_list=None, stale=(), refused=None, stale_r=()):
    by = {}
    for r in rows:
        by.setdefault(r["state"], []).append(r)
    lines = [f"# Families proven without a model\n\n{time.strftime('%Y-%m-%d %H:%M')} · {len(rows)} families, "
             f"{len({r['kind'] for r in rows})} kinds · {round(seconds / 60)} minutes\n",
             "| state | families | kinds |", "|---|---|---|"]
    lines += [f"| {s} | {len(by[s])} | {len({r['kind'] for r in by[s]})} |" for s in ORDER if s in by]
    for s in ORDER:
        if s in by and s not in ("proven", "no solution", "skipped"):
            lines.append(f"\n## {s}\n")
            lines += [f"- **{r['family']}** ({r['split']}): " + "; ".join(r["detail"][:6]) for r in by[s]]
    kinds = sorted({r["kind"] for r in rows if r.get("learnt")})
    if kinds:
        lines.append(f"\n## the answer alone passes, and only the calls could give it ({len(kinds)} kinds)\n\n"
                     "(the words the checks want are in what the tools answered and in nothing the user wrote)\n\n"
                     + ", ".join(kinds))
    for s in ("no solution", "skipped"):
        if s in by:
            kinds = sorted({r["kind"] for r in by[s]})
            lines.append(f"\n## {s} ({len(kinds)} kinds)\n\n" + ", ".join(kinds))
    listed = {n: e for n, e in (refused or {}).items() if any(n in (r["family"], r["kind"]) for r in rows)}
    stale_note = " (STALE: no check of it is met by a refused call any more; take it out of the file)"
    right = {n: e for n, e in listed.items() if not e.get("missing")}
    lacking = {n: e for n, e in listed.items() if e.get("missing")}
    if right:
        lines.append(f"\n## the checked call is refused, and that is right there ({REFUSED}: {len(right)} names)\n")
        lines += [f"- **{n}** ({', '.join(e['codes'])}): {e['why']}" + (stale_note if n in stale_r else "")
                  for n, e in sorted(right.items())]
    if lacking:
        lines.append(f"\n## the checked call is refused because the fixture lacks a stand-in ({REFUSED}, \"missing\": "
                     f"{len(lacking)} names)\n\nThese families only check that the command is named until the stand-in "
                     "exists: a model that names it passes, whatever the system answers.\n")
        lines += [f"- **{n}** ({', '.join(e['codes'])}): missing: {e['missing']}; {e['why']}"
                  + (stale_note if n in stale_r else "") for n, e in sorted(lacking.items())]
    used = {n: why for n, why in (out_list or {}).items() if any(n in (r["family"], r["kind"]) for r in rows)}
    if used:
        lines.append(f"\n## left out ({LEFT_OUT}: skipped, and --require-all lets them through)\n")
        lines += [f"- **{n}**: {why}" + (" (STALE: it is not skipped any more; take it out of the file)"
                                         if n in stale else "") for n, why in sorted(used.items())]
    return "\n".join(lines) + "\n"


def options(argv=None):
    """The command line's options, with the defaults the proof runs with (bench/solutions_from_siblings.py takes them
    the same way, so that "proven" means the same there)."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--only", default="")
    ap.add_argument("--tasks", action="append")
    ap.add_argument("--split-file")
    ap.add_argument("--split-file-only", action="store_true")
    ap.add_argument("--split", default="all", choices=("train", "heldout", "dev", "all"))
    ap.add_argument("--solutions", default=SOLUTIONS)
    ap.add_argument("--variants", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--minutes", type=int, default=5)
    ap.add_argument("--env", action="append", default=None,
                    help="KEY=VALUE for the chat (repeatable); OSYR_APP_TOOLS=named unless one is given")
    ap.add_argument("--app-tools", choices=("each", "one", "named", "choose", "fixed"),
                    help="the form of the applications' tools (docs/APPS-PLAN.md): OSYR_APP_TOOLS for every family")
    ap.add_argument("--out", default=os.path.join(ROOT, "build", "solvable"))
    ap.add_argument("--label", default="last")
    ap.add_argument("--require-all", action="store_true")
    ap.add_argument("--list", action="store_true", help="only say which families have a solution")
    opts = ap.parse_args(argv)
    # (the form of the applications' tools: named, as the exams, unless --app-tools or an --env names one; 22 Dec
    # 2026: with the default in an "append" list, an --env OSYR_APP_TOOLS=fixed came after named instead of in its place)
    opts.env = [e for e in opts.env or [] if not (opts.app_tools and e.startswith("OSYR_APP_TOOLS="))]
    if opts.app_tools:
        opts.env.append(f"OSYR_APP_TOOLS={opts.app_tools}")
    elif not any(e.startswith("OSYR_APP_TOOLS=") for e in opts.env):
        opts.env.insert(0, "OSYR_APP_TOOLS=named")
    opts.temperature, opts.no_shell, opts.write, opts.upstream = 0.0, False, False, None
    # (a work copy of the repository has no image root of its own: the main checkout's, as bench/dryrun.py does)
    if not os.environ.get("OSYR_SANDBOX_ROOT") and not any(
            os.path.isdir(os.path.join(ROOT, d)) for d in ("root", os.path.join("build", "output", "target"))):
        os.environ["OSYR_SANDBOX_ROOT"] = os.path.expanduser("~/osyr/build/output/target")
    return opts


def main():
    opts = options()

    fams = [f for folder in opts.tasks or [os.path.join(HERE, "tasks"), os.path.join(HERE, "wordings")]
            for f in families.load_all(folder)]
    if opts.split_file:
        try:
            from pilot2_extra import load_split
        except ImportError:
            load_split = lambda p: json.load(open(p))   # noqa: E731
        given = load_split(opts.split_file)["families"]
        if opts.split_file_only:
            fams = [f for f in fams if f["id"] in given]
        for f in fams:
            f["split"] = given.get(f["id"], f["split"])
    fams = [f for f in fams if any(t in f["id"] for t in opts.only.split(",")) and opts.split in ("all", f["split"])]
    if opts.list:
        have = [f for f in fams if solution_of(f, opts.solutions)]
        kinds, with_one = {kind_of(f) for f in fams}, {kind_of(f) for f in have}
        print(f"{len(have)} of {len(fams)} families have a solution ({len(with_one)} of {len(kinds)} kinds)")
        print("without: " + ", ".join(sorted(kinds - with_one)))
        return 0

    signal.signal(signal.SIGTERM, bench._terminated)   # (a stopped proof removes its sessions' folders, as run.py)
    out = os.path.join(opts.out, opts.label)
    os.makedirs(os.path.join(out, "runs"), exist_ok=True)
    for old in runfiles.run_glob(os.path.join(out, "runs", "*.json")):
        os.remove(old)
    lock, queue, rows, t0 = threading.Lock(), list(fams), [], time.time()

    def work():
        player = Player()
        try:
            while True:
                with lock:
                    if not queue:
                        return
                    fam = queue.pop(0)
                try:
                    row = prove(fam, player, opts, out)
                except Exception as e:   # (shown, never swallowed: the family is not proven)
                    row = {"family": fam["id"], "kind": kind_of(fam), "split": fam["split"], "state": "ERROR",
                           "detail": [f"{type(e).__name__}: {e}"]}
                with lock:
                    rows.append(row)
                    if row["state"] != "no solution":
                        print(f"[{len(rows)}/{len(fams)}] {row['state']} {row['family']}"
                              + (": " + "; ".join(row["detail"][:3]) if row["detail"] else ""), flush=True)
        finally:
            player.close()

    workers = [threading.Thread(target=work) for _ in range(max(1, opts.jobs))]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    rows.sort(key=lambda r: r["family"])
    with open(os.path.join(out, "results.jsonl"), "w") as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    out_list = left_out(opts.solutions)
    bad, stale = judge(rows, opts.require_all, out_list)
    refused = refused_list(opts.solutions)
    stale_r = stale_refused(rows, refused)
    text = report(rows, time.time() - t0, out_list, stale, refused, stale_r)
    with open(os.path.join(out, "report.md"), "w") as f:
        f.write(text)
    print("\n" + text)
    if stale:
        print(f"stale in {LEFT_OUT}: " + ", ".join(stale))
    if stale_r:
        print(f"stale in {REFUSED}: " + ", ".join(stale_r))
    return 1 if bad or (opts.require_all and (stale or stale_r)) else 0


if __name__ == "__main__":
    sys.exit(main())
