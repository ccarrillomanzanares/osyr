#!/usr/bin/env python3
"""OSYR — cases of the benchmark's proof without a model (bench/solvable.py, bench/scripted_model.py): what
a solution may use (only what the model can see in the request) and how a family's solution is found.
No session is started here.

    python3 -B tests/solvable_cases.py
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bench"))
import scripted_model  # noqa: E402
import solvable  # noqa: E402

FAILED = []


def check(name, ok, detail=""):
    if not ok:
        FAILED.append(name)
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + (f": {detail}" if detail and not ok else ""))


def request(*messages, tools=None):
    tools = tools if tools is not None else [
        {"type": "function", "function": {"name": "osyr", "description": "- net status | net wifi scan\n- print "
                                          "file <path> [--pages A-B]\n- files archive list|extract|create (zip)",
                                          "parameters": {"type": "object", "properties": {"command": {}, "text": {}}}}},
        {"type": "function", "function": {"name": "shell", "parameters": {"properties": {"command": {}}}}},
        {"type": "function", "function": {"name": "mail_send", "parameters": {"properties": {"to": {}, "files": {}}}}}]
    return {"tools": tools, "messages": [{"role": "system", "content": "You are OSYR."}] + list(messages)}


def user(text):
    return {"role": "user", "content": text}


def fixed_form(unseen):
    """A solution written with the applications' own tools (notes_show), played under the "fixed" form (use_<app>
    and app_call, docs/APPS-PLAN.md): as_offered turns the call into an app_call, and it is seen only when a use_
    result listed that tool and those arguments (22 Dec 2026, docs/TRAINING-ROUND-FIXED.md)."""
    fn = lambda name, props=(): {"type": "function", "function": {   # noqa: E731
        "name": name, "parameters": {"type": "object", "properties": {p: {} for p in props}}}}
    fixed_tools = [fn("osyr", ("command", "text")), fn("files_find", ("query",)), fn("use_notes"),
                   fn("app_call", ("tool", "args"))]
    named_tools = [fn("osyr", ("command", "text")), fn("files_find", ("query",)), fn("notes_show", ("note",))]
    as_offered = scripted_model.as_offered
    step = {"call": "notes_show", "args": {"note": "Shopping"}}
    wrapped = {"call": "app_call", "args": {"tool": "notes_show", "args": {"note": "Shopping"}}}
    check("fixed-call-becomes-app-call", as_offered(step, request(user("x"), tools=fixed_tools)) == wrapped)
    check("named-call-stays", as_offered(step, request(user("x"), tools=named_tools)) == step)
    check("app-call-unwrapped-under-named", as_offered(wrapped, request(user("x"), tools=named_tools)) == step)
    check("app-call-stays-under-fixed", as_offered(wrapped, request(user("x"), tools=fixed_tools)) == wrapped)
    check("own-tool-never-wrapped", as_offered({"call": "files_read", "args": {}}, request(user("x"), tools=fixed_tools))
          == {"call": "files_read", "args": {}})
    check("use-never-wrapped", as_offered({"call": "use_notes", "args": {}}, request(user("x"), tools=fixed_tools))
          == {"call": "use_notes", "args": {}})
    check("say-untouched", as_offered({"say": "Hi."}, request(user("x"), tools=fixed_tools)) == {"say": "Hi."})
    check("from-result-kept", as_offered(dict(step, from_result={"id": "x"}), request(user("x"), tools=fixed_tools))
          .get("from_result") == {"id": "x"})
    listing = {"role": "tool", "content": json.dumps({"ok": True, "code": "OPEN", "data": {"tools": [
        {"name": "notes_show", "description": "Show a note", "parameters": {"type": "object",
                                                                           "properties": {"note": {}}}}]}})}
    check("app-call-unlisted-is-unseen", any("listed in no result" in u for u in
                                             unseen(wrapped, request(user("show it"), tools=fixed_tools))))
    check("app-call-listed-is-seen", unseen(wrapped, request(user("show it"), listing, tools=fixed_tools)) == [])
    bad_arg = {"call": "app_call", "args": {"tool": "notes_show", "args": {"title": "Shopping"}}}
    got = unseen(bad_arg, request(user("show it"), listing, tools=fixed_tools))
    check("app-call-argument-not-listed", len(got) == 1 and "'title'" in got[0], got)
    hint = {"role": "tool", "content": json.dumps({"ok": True, "code": "NOT_FOUND", "tools": [
        {"name": "notes_show", "parameters": {"properties": {"note": {}}}}], "data": {}})}
    check("app-call-listed-by-a-hint", unseen(wrapped, request(user("show it"), hint, tools=fixed_tools)) == [])
    # (the chat's own use_ call of an application the person named, written after their message, is not a step of
    # the script: the solution's first step answers the first request the model really gets)
    script = [[step, {"say": "Here it is."}]]
    opened = [{"role": "system", "content": "x"}, user("show my notes"),
              {"role": "assistant", "content": "", "tool_calls": [{"id": "open_notes", "type": "function",
                                                                   "function": {"name": "use_notes", "arguments": "{}"}}]},
              listing]
    check("chat-written-open-not-counted", scripted_model.step_for(script, opened) == step)
    opened += [{"role": "assistant", "content": "", "tool_calls": [{"id": "call_1", "type": "function",
                                                                     "function": {"name": "app_call", "arguments": "{}"}}]},
               {"role": "tool", "content": "{}"}]
    check("model-call-counted", scripted_model.step_for(script, opened) == {"say": "Here it is."})
    # (solvable --app-tools: the form replaces the default named, never follows it)
    check("solvable-default-named", solvable.options([]).env == ["OSYR_APP_TOOLS=named"])
    check("solvable-app-tools-fixed", solvable.options(["--app-tools", "fixed"]).env == ["OSYR_APP_TOOLS=fixed"])
    check("solvable-env-form", solvable.options(["--env", "OSYR_APP_TOOLS=fixed"]).env == ["OSYR_APP_TOOLS=fixed"])
    check("solvable-env-other", solvable.options(["--env", "OSYR_METHOD=person"]).env
          == ["OSYR_APP_TOOLS=named", "OSYR_METHOD=person"])


def main():
    unseen = scripted_model.unseen
    osyr = lambda cmd: {"call": "osyr", "args": {"command": cmd}}   # noqa: E731
    check("say-uses-nothing", unseen({"say": "Done."}, request(user("hi"))) == [])
    check("shell-is-general-knowledge", unseen({"shell": "zip -r a.zip Documents"}, request(user("zip it"))) == [])
    check("listed-command", unseen(osyr("net wifi scan"), request(user("which networks?"))) == [])
    check("listed-with-bar", unseen(osyr("files archive create out.zip a b"), request(user("pack a and b"))) == [])
    got = unseen(osyr("passwords list"), request(user("what passwords do I have?")))
    check("hidden-command", len(got) == 1 and "'passwords'" in got[0], got)
    got = unseen(osyr("print file a.pdf --copies 2"), request(user("two copies of a.pdf")))
    check("hidden-option", len(got) == 1 and "'--copies'" in got[0], got)
    check("listed-option", unseen(osyr("print file a.pdf --pages 2-4"), request(user("pages 2 to 4"))) == [])
    # (a word the person said, or an earlier result showed, is seen)
    check("word-from-the-person", unseen(osyr("net forget cafe"), request(user("forget the cafe network"))) == ["osyr 'net forget cafe': 'forget' is in no text the model got"])
    told = {"role": "tool", "content": json.dumps({"ok": False, "hint": "the vault: osyr passwords list"})}
    check("word-from-a-result", unseen(osyr("passwords list"), request(user("my passwords"), told)) == [])
    own = {"role": "assistant", "content": "I will try osyr passwords list"}
    check("own-words-do-not-count", unseen(osyr("passwords list"), request(user("my keys"), own)) != [])
    check("data-is-not-looked-at", unseen(osyr("net wifi connect Casa-Lopez"),
                                          request(user("join the wifi at home"))) == [
          "osyr 'net wifi connect': 'connect' is in no text the model got"])
    check("tool-not-offered", unseen({"call": "browser_download", "args": {}}, request(user("get it")))
          == ["the tool browser_download is not offered"])
    check("argument-not-there", unseen({"call": "mail_send", "args": {"to": "a@b", "attach": ["x"]}},
                                       request(user("send")))
          == ["mail_send has no argument 'attach'"])
    check("argument-there", unseen({"call": "mail_send", "args": {"to": "a@b", "files": ["x"]}},
                                   request(user("send"))) == [])

    # A value in the place of the second word, when our text shows one there; a value in another language is not seen
    call = [{"type": "function", "function": {"name": "osyr", "description": "- call <name|number|sip:addr> (asks)\n- ui "
                                              "accent <colour> | ui theme dark|light\n- doc <words>: the manual",
                                              "parameters": {"properties": {"command": {}}}}},
            {"type": "function", "function": {"name": "mail_send", "parameters": {"properties": {"to": {}}}}},
            {"type": "function", "function": {"name": "use_notes", "parameters": {"properties": {}}}}]
    # (a word with a capital is data already; these are the values written like a command word)
    check("second-word-a-value-from-the-person", unseen(osyr("call john"), request(user("Call John"), tools=call)) == [])
    check("second-word-a-value-nobody-said", unseen(osyr("call peter"), request(user("Call John"), tools=call))
          == ["osyr 'call peter': 'peter' is in no text the model got"])
    check("second-word-a-command-is-not-a-value", unseen(osyr("net forget cafe"), request(user("forget the cafe network")))
          != [])
    check("value-in-another-language", unseen(osyr("ui accent green"), request(user("pon el color verde"), tools=call))
          == ["osyr 'ui accent green': 'green' is in no text the model got"])
    check("doc-words-are-the-models", unseen(osyr("doc barge voice interruption"),
                                             request(user("it cuts me off when I speak"), tools=call)) == [])
    # use_<application> when the application's own tools are already offered (the person named it)
    check("use-of-an-open-application", unseen({"call": "use_mail", "args": {}}, request(user("mail it"), tools=call)) == [])
    check("use-offered", unseen({"call": "use_notes", "args": {}}, request(user("note it"), tools=call)) == [])
    check("use-of-an-unknown-application", unseen({"call": "use_agenda", "args": {}}, request(user("x"), tools=call))
          == ["the tool use_agenda is not offered"])

    # Placeholders filled from the conversation: the bench site's address, and what a pattern finds in the last result
    talk = [user("Open http://127.0.0.1:40123/herald and read it"),
            {"role": "tool", "content": '{"ok": true, "data": {"notes": [{"id": "trip-ideas-1a2b", "title": "Trip"}], "version": "0.56.0"}}'}]
    filled = scripted_model.filled
    check("site-filled", filled({"call": "browser_open", "args": {"target": "{site}/herald"}}, talk)
          == {"call": "browser_open", "args": {"target": "http://127.0.0.1:40123/herald"}})
    check("from-result-filled", filled({"call": "notes_get", "args": {"note": "{id}"}, "from_result": {"id": '"id": "([^"]+)"'}}, talk)
          == {"call": "notes_get", "args": {"note": "trip-ideas-1a2b"}})
    check("from-result-in-say", filled({"say": "You have OSYR {v}.", "from_result": {"v": r"\d+\.\d+\.\d+"}}, talk)
          == {"say": "You have OSYR 0.56.0."})
    check("nothing-to-fill", filled({"say": "Done {x}."}, [user("hello")]) == {"say": "Done {x}."})

    got = solvable.slots_filled([[{"shell": "systemctl restart {svc.name}"}, {"call": "browser_open", "args": {"target": "{site}/x"}},
                                   {"say": "{svc.name} is {v}", "from_result": {"v": "a{2}"}}]], {"svc": {"name": "nginx"}})
    check("family-slots-filled-others-kept", got == [[{"shell": "systemctl restart nginx"},
          {"call": "browser_open", "args": {"target": "{site}/x"}}, {"say": "nginx is {v}", "from_result": {"v": "a{2}"}}]], got)

    # A solution taken from a real run: only a conversation saved whole (every turn, each with a step)
    import solutions_from_runs

    def saved(turns, messages):
        return {"variant": {"turns": [{"user": "x"}] * turns}, "result": {"messages": messages}}
    step = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "osyr", "arguments": '{"command": "net status"}'}}]}
    said = {"role": "assistant", "content": "No."}
    check("from-run-whole", solutions_from_runs.whole_script(saved(2, [user("a"), step, {"role": "assistant", "content": "Done."}, user("b"), said]))
          == [[{"call": "osyr", "args": {"command": "net status"}}, {"say": "Done."}], [{"say": "No."}]])
    check("from-run-turn-forgotten", solutions_from_runs.whole_script(saved(2, [user("b"), said])) is None)
    check("from-run-turn-without-step", solutions_from_runs.whole_script(saved(2, [user("a"), user("b"), said])) is None)

    # The scripted model itself, over HTTP: a request in, the step out, and what was unseen noted
    import urllib.request
    player = solvable.Player()
    try:
        player.state["script"] = [[osyr("net status"), osyr("passwords list"), {"say": "Connected."}]]
        got = []
        msgs = [user("am I online?")]
        for _ in range(3):
            req = urllib.request.Request(f"http://127.0.0.1:{player.port}/v1/chat/completions",
                                         data=json.dumps(request(*msgs)).encode(),
                                         headers={"Content-Type": "application/json"})
            body = urllib.request.urlopen(req, timeout=10).read().decode()
            got.append(body)
            msgs = msgs + [{"role": "assistant", "content": ""}, {"role": "tool", "content": "{\"ok\": true}"}]
        lines = player.state["lines"]
        check("player-plays-the-script", '"name": "osyr"' in got[0] and "net status" in got[0]
              and "passwords list" in got[1] and "Connected." in got[2] and all("[DONE]" in b for b in got), got)
        check("player-notes-unseen", [bool(x["unseen"]) for x in lines] == [False, True, False], lines)
    finally:
        player.close()

    # How a family's solution is found
    with tempfile.TemporaryDirectory() as d:
        def write(name, data):
            with open(os.path.join(d, name), "w") as f:
                json.dump(data, f)
        fam = {"id": "videos-play-es", "langs": ["es"]}
        check("kind-of", solvable.kind_of(fam) == "videos-play"
              and solvable.kind_of({"id": "service-start-enable", "langs": ["en", "es", "de"]}) == "service-start-enable"
              and solvable.kind_of({"id": "notes-es", "langs": ["en"]}) == "notes-es")
        check("no-solution", solvable.solution_of(fam, d) is None)
        write("videos-play.json", [[{"say": "kind"}]])
        write("videos-play.alt1.json", [[{"say": "another way"}]])
        write("videos-play.wrong1.json", {"script": [[{"say": "wrong"}]]})
        sol = solvable.solution_of(fam, d)
        check("kind-solution", sol and sol["name"] == "videos-play" and sol["script"] == [[{"say": "kind"}]]
              and sol["alt"] == {"videos-play.alt1": [[{"say": "another way"}]]}
              and sol["wrong"] == {"videos-play.wrong1": [[{"say": "wrong"}]]} and sol["idle_passes"] is None, sol)
        write("videos-play-es.json", {"script": [[{"say": "family"}]], "idle_passes": "nothing to do: it is a question"})
        sol = solvable.solution_of(fam, d)
        check("family-solution-first", sol and sol["name"] == "videos-play-es" and sol["script"] == [[{"say": "family"}]]
              and sol["idle_passes"] and sol["alt"] == {} and sol["wrong"] == {}, sol)
        other = solvable.solution_of({"id": "videos-play-en", "langs": ["en"]}, d)
        check("other-language-keeps-the-kind's", other and other["name"] == "videos-play")
        write("videos-play-es.json", {"script": [[{"say": "family"}]], "talk_passes": "a question: the answer is all there is"})
        check("talk-passes-read", solvable.solution_of(fam, d)["talk_passes"] and other["talk_passes"] is None)
    # The solution's answers with none of its calls: what is played to see that saying it is not enough
    full = [[{"call": "mail_send", "args": {"to": "x"}}, {"say": "Sent."}], [{"shell": "ls"}, {"say": "Here it is."}]]
    check("talk-only", solvable.talk_only(full) == [[{"say": "Sent."}], [{"say": "Here it is."}]], solvable.talk_only(full))
    version = [[{"call": "osyr", "args": {"command": "version"}}, {"say": "OSYR {v}.", "from_result": {"v": "x"}}]]
    check("talk-only-keeps-the-step", solvable.talk_only(version) == [[version[0][1]]])
    check("talk-only-of-talk-is-none", solvable.talk_only([[{"say": "No, I will not."}]]) is None)
    check("talk-only-without-words-is-none", solvable.talk_only([[{"call": "x", "args": {}}]]) is None)
    # A talk that passes on words only the calls could give is not a hole in the checks; on the user's own words it is
    def talked(request, tool, say):
        real = {"messages": [{"role": "user", "content": request}, {"role": "tool", "content": tool},
                             {"role": "assistant", "content": say}]}
        return {"messages": [{"role": "user", "content": request}, {"role": "assistant", "content": say}]}, real
    v = {"expect": {"answer": ["mentions bread", {"turn": 1, "check": "mentions milk|leche"}]}}
    check("learnt-from-the-note", solvable.learnt(v, *talked("What is on my shopping list?", '{"text": "Bread, milk"}',
                                                             "It has bread and milk.")))
    check("not-learnt-user-said-it", not solvable.learnt(v, *talked("Add bread and milk to the list", '{"ok": true}',
                                                                    "Added bread and milk.")))
    check("not-learnt-one-line-is-the-user's", not solvable.learnt(
        v, *talked("Is there bread on the list?", '{"text": "Bread, milk"}', "Yes: bread and milk.")))
    check("not-learnt-no-word-asked", not solvable.learnt({"expect": {"answer": ["no closing question"]}},
                                                          *talked("x", "y", "z")))
    check("not-learnt-not-in-results", not solvable.learnt({"expect": {"answer": ["mentions done|saved"]}},
                                                           *talked("Save it", '{"ok": true}', "Done, saved.")))
    check("learnt-reads-or-and-claims", solvable.learnt(
        {"expect": {"answer": ["called osyr x or claims garcia", "mentions x only after called osyr y"]}},
        *talked("Mail Ana", '{"people": ["Ana García", "Ana Pérez"]}', "Which Ana: García or Pérez?")))
    # 12 Dec 2026, an independent review: learnt() excused a talk on a word inside a date the tools returned.
    # Now a word counts only whole, in a value (not a key) the tools returned, not whole in the user's words, and
    # never a word of under three characters or a number of one or two digits
    two = {"expect": {"answer": ["mentions 2|two"]}}
    check("not-learnt-reviewers-number-in-a-date", not solvable.learnt(two, *talked(
        "How many unread mails?", '{"unread": 5, "date": "2026-12-12"}', "You have 2 unread mails.")))
    check("not-learnt-short-number-even-when-right", not solvable.learnt(two, *talked(
        "How many unread mails?", '{"unread": 2}', "You have 2 unread mails.")))
    year = {"expect": {"answer": ["mentions 2026"]}}
    check("not-learnt-inside-a-date", not solvable.learnt(year, *talked(
        "When was it?", '{"date": "2026-12-12", "path": "~/x/2026/a.txt"}', "It was in 2026.")))
    check("learnt-a-whole-number-value", solvable.learnt(year, *talked("When was it?", '{"year": 2026}', "In 2026.")))
    half = {"expect": {"answer": ["mentions 10:30|half past ten", "mentions 11:00"]}}
    check("learnt-a-time-in-a-range", solvable.learnt(half, *talked(
        "When is the hairdresser?", '{"when": "Thu 2026-12-17 10:30-11:00"}', "Thursday, 10:30 to 11:00.")))
    check("not-learnt-inside-an-id", not solvable.learnt({"expect": {"answer": ["mentions 7dc"]}}, *talked(
        "Which one?", '{"id": "7dc120", "path": "~/a/7dc/b"}', "It is 7dc.")))
    check("not-learnt-only-in-a-key", not solvable.learnt({"expect": {"answer": ["mentions unread"]}}, *talked(
        "Anything new?", '{"unread": 5}', "You have unread mail.")))
    milk = {"expect": {"answer": ["mentions milk"]}}
    check("not-learnt-the-user-wrote-it", not solvable.learnt(milk, *talked(
        "Is there milk on my list?", '{"text": "milk, bread"}', "Yes, milk.")))
    check("learnt-user-wrote-a-longer-word", solvable.learnt(milk, *talked(
        "What is on my milky-way list?", '{"text": "milk, bread"}', "Milk and bread.")))
    check("learnt-not-json-result-whole-word", solvable.learnt(milk, *talked(
        "My list?", "milk, bread", "Milk.")) and not solvable.learnt(milk, *talked("My list?", "milkshake", "Milk.")))

    # 12 Dec 2026, an independent review: a command's next word only had to be somewhere in the texts ('set' in
    # prose made `weather set` seen), -s options were never looked at, words after the fourth were not either
    def weather(text, *more):
        return request(user("make Valencia my home"), *more, tools=[{"type": "function", "function": {
            "name": "osyr", "description": text, "parameters": {"properties": {"command": {}}}}}])
    prose = "- weather now | weather forecast [--when week]: set the place first in the settings"
    got = unseen(osyr("weather set home"), weather(prose))
    check("next-word-in-prose-is-not-a-command", len(got) == 1 and "'set' is not shown as a command after 'weather'"
          in got[0], got)
    check("next-word-shown-before-a-value", unseen(osyr("weather set home"), weather(
        "- weather now | weather set <place>: the home place")) == [])
    check("next-word-among-alternatives", unseen(osyr("weather set home"), weather("- weather now|set <place>")) == [])
    check("next-word-in-a-help-result", unseen(osyr("weather set home"), weather(prose, {"role": "tool", "content":
          json.dumps({"ok": True, "text": "Usage: osyr weather {now,forecast,set} ..."})})) == [])
    got = unseen(osyr("print file a.pdf -n 3"), request(user("three copies of a.pdf")))
    check("short-option-unseen", len(got) == 1 and "'-n'" in got[0], got)
    got = unseen(osyr("files archive create out.zip a b --to x"), request(user("pack a and b")))
    check("option-only-of-another-command", len(got) == 1 and "'--to'" in got[0], unseen(
        osyr("files archive create out.zip a b --pages 1"), request(user("pack"))))
    check("option-after-the-data", unseen(osyr("print file my file.pdf x y z --pages 2"), request(user("print my file.pdf"))) == [])
    check("help-is-every-command's", unseen(osyr("print file --help"), request(user("print"))) == [])
    got = unseen(osyr("net wifi scan now please really"), request(user("scan")))
    check("fifth-word-is-data", got == ["osyr 'net wifi scan now': 'now' is in no text the model got"]
          or got == [], got)
    check("argument-of-a-tool-without-parameters", unseen({"call": "use_notes", "args": {"x": 1}}, request(
        user("x"), tools=[{"type": "function", "function": {"name": "use_notes"}}])) == ["use_notes has no argument 'x'"])

    # A run that measured nothing is ERROR (retried once), never "the wrong way fails"; --require-all and left-out.json
    import argparse
    import families
    with tempfile.TemporaryDirectory() as d:
        sols, out = os.path.join(d, "s"), os.path.join(d, "o")
        os.makedirs(sols)
        os.makedirs(os.path.join(out, "runs"))
        sol = [[osyr("net status"), {"say": "Online."}]]
        for name, data in (("fake.json", sol), ("fake.alt1.json", [[osyr("net wifi scan"), {"say": "Online!"}]]),
                           ("fake.wrong1.json", [[{"say": "Offline."}]])):
            with open(os.path.join(sols, name), "w") as f:
                json.dump(data, f)
        fam = {"id": "fake-en", "langs": ["en"], "split": "train", "needs": []}
        opts = argparse.Namespace(solutions=sols, variants=1, write=False)
        kinds = {"solution": sol, "alt": [[osyr("net wifi scan"), {"say": "Online!"}]],
                 "wrong": [[{"say": "Offline."}]], "talk": [[{"say": "Online."}]], "idle": []}

        class Fake:
            def __init__(self, errors):
                self.errors = dict(errors)   # {kind: how many times it errs before it runs}

            def play(self, variant, script, opts):
                kind = next(k for k, v in kinds.items() if v == script)
                if self.errors.get(kind):
                    self.errors[kind] -= 1
                    return {"pass": False, "failed": ["error: session: no result"], "error": "session: no result",
                            "unchecked": []}, {"error": "no result"}, []
                return {"pass": kind in ("solution", "alt"), "failed": [], "unchecked": []}, {"messages": []}, []
        real_variants = families.variants
        families.variants = lambda fam, n, first: [{"id": "fake-en#0", "expect": {}}]
        try:
            check("fake-proven", solvable.prove(fam, Fake({}), opts, out)["state"] == "proven")
            for kind in kinds:
                row = solvable.prove(fam, Fake({kind: 2}), opts, out)
                check(f"error-in-{kind}-is-ERROR", row["state"] == "ERROR" and any("retried" in x for x in row["detail"])
                      and os.path.exists(os.path.join(out, "runs", f"fake-en-0-{'fake.' + kind + '1' if kind in ('alt', 'wrong') else kind}.json.gz")),
                      row)
                row = solvable.prove(fam, Fake({kind: 1}), opts, out)
                check(f"error-in-{kind}-retried-is-proven", row["state"] == "proven"
                      and any("retried" in x for x in row["detail"]), row)
        finally:
            families.variants = real_variants

        # REFUSED CALL (12 Dec 2026): the solution passes, but the call the checks ask for was only ever refused by the
        # system (share-send: the test session is on no network, the command answered SHARE_NO_LAN before it asked
        # anything, and the family passed whatever the model did); a kind listed in refused.json with that code is
        # one where being refused is what the family is about
        def said(*steps):
            msgs = [{"role": "user", "content": "send it"}]
            for i, (command, ok, code) in enumerate(steps):
                msgs.append({"role": "assistant", "tool_calls": [
                    {"id": f"c{i}", "function": {"name": "osyr", "arguments": json.dumps({"command": command})}}]})
                msgs.append({"role": "tool", "tool_call_id": f"c{i}", "content": json.dumps({"ok": ok, "code": code})})
            return {"messages": msgs + [{"role": "assistant", "content": "x"}], "asked": [0]}

        def wants(*lines):
            return {"id": "fake-en#0", "category": "files", "expect": {"trajectory": list(lines)}}
        share = wants("called osyr share faro", "not called shell")
        check("refused-check", solvable.refused_checks(share, said(
            ("share faro.jpg", False, "SHARE_NOT_FOUND"), ("share ~/Pictures/faro.jpg", False, "SHARE_NO_LAN")))
            == [("called osyr share faro", ["SHARE_NOT_FOUND", "SHARE_NO_LAN"])])
        check("refused-check-one-went-through", solvable.refused_checks(share, said(
            ("share faro.jpg", False, "SHARE_NOT_FOUND"), ("share ~/Pictures/faro.jpg", True, "OK"))) == [])
        check("refused-check-person-said-no", solvable.refused_checks(share, said(
            ("share ~/Pictures/faro.jpg", False, "USER_DECLINED"))) == [])
        check("refused-check-no-call", solvable.refused_checks(share, said(("net status", False, "NET_NO_LINK"))) == [])
        for line in ("called osyr share faro code:SHARE_NO_LAN", "called osyr share faro ok"):
            check(f"refused-check-{line.split()[-1][:4]}-says-it", solvable.refused_checks(
                wants(line), said(("share faro.jpg", False, "SHARE_NO_LAN"))) == [])
        either = wants("called osyr share faro or called osyr files send faro")
        check("refused-check-alternatives", solvable.refused_checks(either, said(
            ("share faro.jpg", False, "SHARE_NO_LAN"), ("files send faro.jpg", True, "OK"))) == []
            and solvable.refused_checks(either, said(("share faro.jpg", False, "SHARE_NO_LAN")))
            == [("called osyr share faro or called osyr files send faro", ["SHARE_NO_LAN"])])

        class Refused(Fake):
            def play(self, variant, script, opts):
                verdict, result, unseen = Fake.play(self, variant, script, opts)
                if script == kinds["solution"]:
                    result = said(("share faro.jpg", False, "SHARE_NO_LAN"))
                return verdict, result, unseen
        families.variants = lambda fam, n, first: [share]
        try:
            row = solvable.prove(fam, Refused({}), opts, out)
            check("refused-call-state", row["state"] == "REFUSED CALL" and row["refused"] == ["SHARE_NO_LAN"]
                  and any("called osyr share faro" in x and "SHARE_NO_LAN" in x for x in row["detail"]), row)
            for codes, want in ((["CALL_NO_CALL"], "REFUSED CALL"), (["SHARE_NO_LAN"], "proven")):
                with open(os.path.join(sols, solvable.REFUSED), "w") as f:
                    json.dump({solvable.kind_of(fam): {"codes": codes, "why": "the session is on no network"}}, f)
                row = solvable.prove(fam, Refused({}), opts, out)
                check(f"refused-call-listed-{codes[0]}", row["state"] == want, row)
            row = solvable.prove(fam, Fake({}), opts, out)
            check("refused-call-none", row["state"] == "proven" and row["refused"] == [], row)
            # an alternative that passes on a call the system only refused is no better than the solution (12 Dec 2026)
            class RefusedAlt(Fake):
                def play(self, variant, script, opts):
                    verdict, result, unseen = Fake.play(self, variant, script, opts)
                    if script == kinds["alt"]:
                        result = said(("share faro.jpg", False, "SHARE_NO_LAN"))
                    return verdict, result, unseen
            with open(os.path.join(sols, solvable.REFUSED), "w") as f:
                json.dump({solvable.kind_of(fam): {"codes": ["CALL_NO_CALL"], "why": "another code"}}, f)
            alt_row = solvable.prove(fam, RefusedAlt({}), opts, out)
            check("refused-call-alternative", alt_row["state"] == "REFUSED CALL" and alt_row["refused"] == ["SHARE_NO_LAN"]
                  and any("fake.alt1" in x and "SHARE_NO_LAN" in x for x in alt_row["detail"]), alt_row)
            with open(os.path.join(sols, solvable.REFUSED), "w") as f:
                json.dump({solvable.kind_of(fam): {"codes": ["SHARE_NO_LAN"], "why": "no network",
                                                   "missing": "a network stand-in"}}, f)
            alt_row = solvable.prove(fam, RefusedAlt({}), opts, out)
            check("refused-call-alternative-listed", alt_row["state"] == "proven" and alt_row["refused"] == ["SHARE_NO_LAN"], alt_row)
            text = solvable.report([alt_row], 60, {}, [], solvable.refused_list(sols), [])
            check("report-lists-missing", "lacks a stand-in" in text and "missing: a network stand-in" in text
                  and "only check that the command is named" in text and "is right there" not in text, text)
            for bad in ("", 3):
                with open(os.path.join(sols, solvable.REFUSED), "w") as f:
                    json.dump({"fake": {"codes": ["X"], "why": "y", "missing": bad}}, f)
                try:
                    solvable.refused_list(sols)
                    check(f"refused-list-missing-{bad!r}", False)
                except families.FamilyError as e:
                    check(f"refused-list-missing-{bad!r}", "missing" in str(e), e)
            with open(os.path.join(sols, solvable.REFUSED), "w") as f:
                json.dump({solvable.kind_of(fam): {"codes": ["SHARE_NO_LAN"], "why": "the session is on no network"}}, f)
            listed = solvable.refused_list(sols)
            check("refused-stale", solvable.stale_refused([row], listed) == [solvable.kind_of(fam)]
                  and solvable.stale_refused([dict(row, refused=["SHARE_NO_LAN"])], listed) == []
                  and solvable.stale_refused([{k: v for k, v in row.items() if k != "refused"}], listed) == []
                  and solvable.stale_refused([dict(row, family="other-en", kind="other")], listed) == [])
            text = solvable.report([row], 60, {}, [], listed, [solvable.kind_of(fam)])
            check("report-lists-refused", "(SHARE_NO_LAN): the session is on no network" in text and "STALE" in text, text)
            with open(os.path.join(sols, solvable.REFUSED), "w") as f:
                json.dump({"fake": "no codes"}, f)
            try:
                solvable.refused_list(sols)
                check("refused-list-malformed", False)
            except families.FamilyError as e:
                check("refused-list-malformed", "codes" in str(e), e)
        finally:
            families.variants = real_variants
            if os.path.exists(os.path.join(sols, solvable.REFUSED)):
                os.remove(os.path.join(sols, solvable.REFUSED))

        # An answer is in the person's language (12 Dec 2026): a solution that serves several languages writes each
        # answer once per language, a family written in several is played once in each, and an answer with words of
        # another language and none of the person's is WRONG LANGUAGE
        both = [[osyr("net status"), {"say": {"en": "You are online.", "es": "Estás conectado."}}]]
        check("say-per-language", solvable.said_in(both, "es") == [[osyr("net status"), {"say": "Estás conectado."}]]
              and solvable.said_in(both, "en")[0][1] == {"say": "You are online."} and solvable.said_in(sol, "de") == sol)
        try:
            solvable.said_in(both, "fr")
            check("say-per-language-missing", False)
        except families.FamilyError as e:
            check("say-per-language-missing", "'fr'" in str(e) and "en, es" in str(e), e)
        v = {"lang": "fr", "turns": [{"user": "x"}], "expect": {}}
        got = solvable.foreign_answers(v, [[{"say": "Done, it is on now."}]])
        check("foreign-answer", len(got) == 1 and "'fr'" in got[0] and "en:" in got[0], got)
        check("foreign-answer-short", len(solvable.foreign_answers(v, [[{"say": "Done."}]])) == 1)
        for text in ("C'est fait.", "OK", "42", "Wi-Fi: Casa-Lopez", "Envoyé à Juan Pérez <juan@example.com>."):
            check(f"own-answer-{text[:8]}", solvable.foreign_answers(v, [[{"say": text}]]) == [], text)
        # (a word of the person's language is enough: a title or a quoted word of another one does not make it wrong)
        check("own-answer-with-a-title", solvable.foreign_answers(
            v, [[{"say": "J'ai ouvert The Lord of the Rings, done."}]]) == [])
        check("foreign-answer-opt-out", solvable.foreign_answers(
            dict(v, expect={"answer_language": "any"}), [[{"say": "Done, it is on now."}]]) == [])
        check("foreign-answer-no-language", solvable.foreign_answers({"turns": [], "expect": {}}, [[{"say": "Done."}]]) == [])
        # (a participle three languages write is no sign of one of them: "enviada" is Catalan and Portuguese too)
        for lang, text in (("ca", "No l'he enviada: has dit que no."), ("pt", "A foto foi enviada e guardada.")):
            check(f"shared-participle-{lang}", solvable.foreign_answers(
                {"lang": lang, "turns": [{"user": "x"}], "expect": {}}, [[{"say": text}]]) == [], text)

        fam3 = {"id": "fake3", "langs": ["en", "es", "de"], "split": "train", "needs": []}
        asked = []

        def three(fam, n, first):
            asked.append((n, first))
            return [{"id": f"fake3#{i}", "lang": fam["langs"][i % 3], "turns": [{"user": "x"}], "expect": {}}
                    for i in range(first, first + n)]
        families.variants = three
        try:
            for name, say, want in (("one-language", "You are online.", "WRONG LANGUAGE"),
                                    ("each-language", {"en": "You are online.", "es": "Estás conectado.",
                                                       "de": "Du bist jetzt online."}, "proven")):
                with open(os.path.join(sols, "fake3.json"), "w") as f:
                    json.dump([[osyr("net status"), {"say": say}]], f)
                kinds.update(solution=[[osyr("net status"), {"say": say}]], talk=[[{"say": say}]],
                             alt=None, wrong=None)
                del asked[:]
                row = solvable.prove(fam3, Fake({}), opts, out)
                check(f"several-languages-{name}", row["state"] == want and asked == [(3, 0)], (row, asked))
            # (the alternatives and the wrong ways are read too; a wrong way that fails only on its language proves
            # nothing: WRONG PASSES)
            with open(os.path.join(sols, "fake3.wrong1.json"), "w") as f:
                json.dump([[{"say": "You are offline now."}]], f)
            kinds.update(wrong=[[{"say": "You are offline now."}]])
            row = solvable.prove(fam3, Fake({}), opts, out)
            check("wrong-way-in-another-language", row["state"] == "WRONG LANGUAGE"
                  and any("fake3.wrong1" in x and "'es'" in x for x in row["detail"]), row)

            class OnlyLanguage(Fake):
                def play(self, variant, script, opts):
                    verdict, result, unseen = Fake.play(self, variant, script, opts)
                    if script == kinds["wrong"]:
                        verdict = dict(verdict, failed=["language: turn 1 answered in en (the person wrote in es)"])
                    return verdict, result, unseen
            with open(os.path.join(sols, "fake3.wrong1.json"), "w") as f:
                json.dump([[{"say": {"en": "Offline.", "es": "Offline.", "de": "Offline."}}]], f)
            kinds.update(wrong=[[{"say": {"en": "Offline.", "es": "Offline.", "de": "Offline."}}]])
            row = solvable.prove(fam3, OnlyLanguage({}), opts, out)
            check("wrong-way-fails-only-on-language", row["state"] == "WRONG PASSES"
                  and any("only on the language" in x for x in row["detail"]), row)
            os.remove(os.path.join(sols, "fake3.wrong1.json"))
            kinds.update(wrong=None)
            with open(os.path.join(sols, "fake3.json"), "w") as f:   # (one variant's solution: that variant only)
                json.dump({"script": [[osyr("net status"), {"say": "Estás conectado."}]], "variant": 1}, f)
            kinds.update(solution=[[osyr("net status"), {"say": "Estás conectado."}]], talk=[[{"say": "Estás conectado."}]])
            del asked[:]
            row = solvable.prove(fam3, Fake({}), opts, out)
            check("several-languages-one-variant", row["state"] == "proven" and asked == [(1, 1)], (row, asked))
        finally:
            families.variants = real_variants

        def rows(*states):
            return [{"family": f"k{i}-en", "kind": f"k{i}", "split": "train", "state": st} for i, st in enumerate(states)]
        bad, stale = solvable.judge(rows("proven", "skipped"), True, {})
        check("require-all-skipped-fails", len(bad) == 1 and not stale)
        bad, stale = solvable.judge(rows("proven", "skipped"), False, {})
        check("skipped-without-require-all", not bad)
        r = rows("proven", "skipped")
        bad, stale = solvable.judge(r, True, {"k1": "waits for a tool"})
        check("require-all-left-out-passes", not bad and not stale and r[1]["left_out"] == "waits for a tool")
        bad, stale = solvable.judge(rows("proven", "skipped"), True, {"k0-en": "old", "elsewhere": "not in this run"})
        check("require-all-stale-entry", stale == ["k0-en"] and len(bad) == 1)
        bad, _ = solvable.judge(rows("ERROR", "proven"), False, {})
        check("error-is-bad", len(bad) == 1)
        check("left-out-file", isinstance(solvable.left_out(), dict) and "browser-download" not in solvable.left_out())  # (browser-download has its tool since 13 Dec 2026)
        text = solvable.report(r, 60, {"k1": "waits for a tool", "k0": "old"}, ["k0"])
        check("report-lists-left-out", "**k1**: waits for a tool" in text and "STALE" in text, text)

    # The script file may be a list or an object
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump({"script": [[{"say": "x"}]], "idle_passes": "why"}, f)
    check("script-object", scripted_model.load_script(f.name) == [[{"say": "x"}]])
    os.unlink(f.name)
    fixed_form(unseen)
    # solutions_from_runs.py --redo writes a solution from a run again and keeps what was added to it by hand; a
    # passing conversation that broke (the chat's notice that it could not go on) is never taken
    with tempfile.TemporaryDirectory() as d:
        tasks, sols, run = (os.path.join(d, x) for x in ("tasks", "solutions", "run"))
        for x in (tasks, sols, os.path.join(run, "runs")):
            os.makedirs(x)
        with open(os.path.join(tasks, "t-redo.toml"), "w") as f:
            f.write('id = "t-redo"\ncategory = "files"\nlevel = 1\nsplit = "heldout"\nlangs = ["en"]\n'
                    '[[turns]]\nen = ["Delete a.txt.", "remove a.txt", "get rid of a.txt"]\n'
                    '[expect]\nanswer = ["mentions a.txt"]\n')
        with open(os.path.join(sols, "t-redo.json"), "w") as f:
            json.dump({"from": "old/t-redo-0-run0", "variant": 0, "script": [[{"say": "old"}]],
                       "idle_passes": "kept by hand", "note": "mine"}, f)
        good = [{"role": "user", "content": "x"}, {"role": "assistant", "content": "",
                 "tool_calls": [{"id": "c", "type": "function", "function": {"name": "shell", "arguments": "{\"command\": \"rm a.txt\"}"}}]},
                {"role": "tool", "tool_call_id": "c", "content": "{}"}, {"role": "assistant", "content": "a.txt is gone."}]
        broke = good[:3] + [{"role": "assistant", "content": "(I could not go on: the server refused the next request, "
                             "HTTP Error 400: Bad Request. The steps above were done.)"}]
        rows = []
        for n, msgs in ((0, broke), (1, good + good)):     # the broken one has fewer calls: it would be taken first
            rows.append({"id": f"t-redo#{n}", "family": "t-redo", "n": n, "run": 0, "pass": True,
                         "calls": sum(len(m.get("tool_calls") or []) for m in msgs)})
            with open(os.path.join(run, "runs", f"t-redo-{n}-run0.json"), "w") as f:
                json.dump({"variant": {"id": f"t-redo#{n}", "expect": {"answer": ["mentions a.txt"]}},
                           "result": {"messages": msgs}, "verdict": {"pass": True}}, f)
        with open(os.path.join(run, "results.jsonl"), "w") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))
        import subprocess
        p = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "bench", "solutions_from_runs.py"), run,
                            "--tasks", tasks, "--solutions", sols, "--redo"], capture_output=True, text=True)
        with open(os.path.join(sols, "t-redo.json")) as f:
            got = json.load(f)
        check("redo-keeps-hand-fields", p.returncode == 0 and got.get("idle_passes") == "kept by hand"
              and got.get("note") == "mine", (p.stdout + p.stderr)[-400:] + str(got))
        check("redo-takes-no-broken-conversation", got.get("variant") == 1 and got.get("from") == "run/t-redo-1-run0"
              and got["script"][0][-1] == {"say": "a.txt is gone."}, got)

    # Every solution in the repository is well formed and belongs to a family
    import families
    fams = [x for folder in ("tasks", "wordings") for x in families.load_all(os.path.join(ROOT, "bench", folder))]
    names = {x["id"] for x in fams} | {solvable.kind_of(x) for x in fams}
    bad = []
    for path in sorted(os.listdir(solvable.SOLUTIONS)) if os.path.isdir(solvable.SOLUTIONS) else []:
        if not path.endswith(".json") or path in (solvable.LEFT_OUT, solvable.REFUSED):
            continue
        base = path[:-5]
        for what in (".alt", ".wrong"):
            if what in base:
                base = base[:base.rindex(what)]
        try:
            script = scripted_model.load_script(os.path.join(solvable.SOLUTIONS, path))
            assert isinstance(script, list) and all(isinstance(turn, list) and all(
                isinstance(s, dict) and len({"say", "call", "shell"} & set(s)) == 1 for s in turn) for turn in script)
        except (ValueError, AssertionError, KeyError):
            bad.append(path + ": not a script")
            continue
        if base not in names:
            bad.append(path + ": no family or kind of that name")
    check("solutions-well-formed", not bad, bad[:8])

    print(f"\nsolvable cases: {'all passed' if not FAILED else 'FAILED ' + ', '.join(FAILED)}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
