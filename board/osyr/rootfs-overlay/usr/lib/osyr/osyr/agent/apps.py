"""The Falken applications as the model's tools (docs/ARCHITECTURE.md, "How an application is wired
into OSYR"). Nothing here knows any application: each says what it can do (falkencli.described())
and that becomes the tools, the paragraph of the system prompt about applications and the way a
capability is spelled for the model. Built once, when a chat starts: the tools must be the same in
every request of a chat.

Moved here from osyr-chat (7 Dec 2026) so that the laptop's chat and the phone's app build the same
tools from the same code.
"""
import re
import unicodedata

from .. import appcall, falkencli

# A web address as people write it: with its scheme, or starting with www. (bench.site, 127.0.0.1:8080/x too)
WEB_ADDRESS = re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>\"'\u201c\u201d\u00ab\u00bb]+")
# Text in quotes is what the person wants written or kept ('save "see www.x.org" in my notes'), not read
QUOTED = re.compile("\"[^\"]*\"|\u201c[^\u201d]*\u201d|\u00ab[^\u00bb]*\u00bb|(?<!\\w)'[^']*'(?!\\w)")
# A request to open, visit, read or ask about a page, in the seven languages (accents taken away first)
READ_PAGE = re.compile(
    r"\b(?:open|go|visit|read|check|look|see|show|browse|load|what|whats|tell|summari[sz]e|"
    r"abre|abrir|ve|ir|vete|visita|visitar|lee|leer|leeme|mira|mirar|revisa|comprueba|ensename|muestra|dime|que|"
    r"cual|resume|resumeme|"
    r"ouvre|ouvrir|va|aller|visite|lis|lire|regarde|montre|dis|quoi|qu|resume|"
    r"obre|obrir|ves|vagi|llegeix|llegir|mira|mostra|digues|"
    r"offne|offnen|geh|besuche|lies|lesen|schau|zeig|was|sag|"
    r"apri|aprire|vai|visita|leggi|leggere|mostra|dimmi|cosa|che|"
    r"abra|abrir|vai|visite|ler|olha|mostra|diz|diga|"
    # (downloading from it is the browser's too: browser.download, 13 Dec 2026)
    r"download|descarga|descargar|descargame|descargalo|descargala|baja|bajame|bajar|telecharge|telecharger|"
    r"descarrega|descarregar|baixa|baixar|baixa-me|lade|herunterladen|runterladen|scarica|scaricare|scaricami|"
    r"scaricalo|descarregue)\b")


def asks_for_page(text):
    """Does the request ask to open, visit or read the web address in it (or is the address all it says)? An
    address inside quotes, or one only handed to another application to keep, does not count."""
    plain = "".join(c for c in unicodedata.normalize("NFD", str(text).lower()) if unicodedata.category(c) != "Mn")
    plain = QUOTED.sub(" ", plain)
    if not WEB_ADDRESS.search(plain):
        return False
    rest = WEB_ADDRESS.sub(" ", plain)
    return not re.search(r"\w", rest) or bool(READ_PAGE.search(rest))

# Each capability is a tool of its own ('notes_show'): a small model chooses a tool by its name far
# better than a command inside the long description of the osyr tool (measured with the 4B on
# 4 Dec 2026: asked to show a note, it read it out; asked for a fact kept in a note, it looked at
# the screen). The osyr tool still runs the same commands ('notes show ...') for whoever writes them.
# The form of those tools (docs/APPS-PLAN.md). "each": a tool per capability, as above, the form the
# untrained 4B chose best with. "one" (OSYR_APP_TOOLS=one): a tool per application, named after it,
# whose 'action' is the capability: about half the tokens, and one tool more per application however
# many capabilities it has; the form to train the model on. Either way the call runs the same command.
# Two more forms keep the tool per capability but give it only for the applications the chat needs
# (docs/APPS-PLAN.md, A and B): each other application is one small tool, use_<app>, that opens it.
# "named" (A): an application the user names, or whose use_ tool the model calls, is opened from the next
# request on. "choose" (B): the same, and before the first answer one short request asks the model which
# application the message needs. A change of tools makes the local model read the whole prompt again.
# "named" is the default since 7 Dec 2026 (run ab1: the 4B lost fewest conversations with it, the Qwen4 the
# same in every form, and its prompt is the smallest); OSYR_APP_TOOLS=each gives the tool per capability.
# "fixed" (docs/APPS-PLAN.md): the use_<app> tools of "named", but the list of tools never changes. use_<app>
# answers with the application's tools written in its result, and the model runs them with one more fixed tool,
# app_call (tool, args). Every model this chat uses (the laptop's 4B, the VPS's 35B) is a hybrid one: llama.cpp
# keeps its state only for a prompt that grows at the end, and its template writes the tools first, so under
# "named" every opened application was the whole conversation read again (9 Dec: 8 such reads, 6 to 25 minutes
# each, in one day on the VPS's 35B). Under "fixed" opening one only adds its tools at the end.
# The default depends on the provider the chat starts with (9 Dec 2026, after the Lambda run: the 35B
# 70.7 % fixed against 69.5 % named, the 4B 55.5 % against 63.0 %): "fixed" for a provider that is not the local
# model (the laptop with the VPS's 35B through its own provider), "named" for the local model. OSYR_APP_TOOLS
# chooses any form for every provider.
FORMS = ("each", "one", "named", "choose", "fixed")
# Everyday names of an application that its own description does not say, put after its name in its use_<app> tool
# (22 Dec 2026, the owner's 2019 PC: for a request about the calendar the 4B opened Mail, then Notes, 17 minutes; the
# agenda's use_ tool never said "calendar"). One word each: it is in every request of every chat
ALSO_CALLED = {"agenda": "calendar"}
APP_CALL = appcall.NAME


def form_of(value, provider=None):
    """The form asked for (OSYR_APP_TOOLS), or the default for this provider: "fixed" for one that is not the
    local model, "named" for the local model and when the provider is not known."""
    if value in FORMS:
        return value
    return "fixed" if isinstance(provider, dict) and provider.get("local") is False else "named"


class Applications:
    """The installed applications as tools.

    tools       tool name -> (application, capability or host command, its text parameter, required, all)
    definitions their definitions, as the model gets them
    notes       what each application says about itself as a whole
    open_world  tools that read the open world (the browser's pages), not something the user keeps
    quiet       tools that only read what the user keeps and change nothing, not even the screen (the
                capability says readOnlyHint and idempotentHint, and neither openWorldHint nor falken/view):
                the same call with the same result says nothing new (Agent.same_as_before, is_quiet)
    quiet_bare  read-only tools that are not idempotent and need no argument (browser_tabs, whose switch
                and close act): quiet only when called with no argument, their listing form (is_quiet)
    one         under "one": application -> its actions (capabilities and host commands), in order
    groups      under "named" and "choose": application -> its tools, given once it is open
    stubs       and the tool that opens it: use_<app> -> application
    about       application -> what it says it is (for the choosing request)
    spell       the pattern of a capability as its host writes it ('notes.show'), or None
    """

    def __init__(self, form=None, own=(), described=None, provider=None):
        """own: the names of the chat's own tools (an application's tool never takes one).
        described: what the applications say of themselves (falkencli.described()); [] for none.
        provider: the one the chat starts with, for the default form (form_of)."""
        self.form = form_of(form, provider)
        self.own = tuple(own)
        self.tools, self.definitions, self.notes = {}, [], []
        self.open_world, self.one, self.groups, self.stubs, self.about = set(), {}, {}, {}, {}
        self.quiet, self.quiet_bare = set(), set()
        self.app_notes = {}  # application -> its note ("About notes: ..."), as in notes
        self.notes = self._build(falkencli.described() if described is None else described)
        # An application writes a capability, in its hints and instructions, as its host knows it
        # ('notes.show'); the model reads the name of the tool it was given ('notes_show')
        self.spell = re.compile(r"(?<![\w.])(?:" + "|".join(
            re.escape(f"{app}.{capability}") for app, capability, *_ in
            sorted(self.tools.values(), key=lambda v: -len(v[1]))) + r")(?!\w)") if self.definitions else None
        self.notes = [self.tool_names(n) for n in self.notes]
        self.app_notes = {app: self.tool_names(n) for app, n in self.app_notes.items()}
        for t in {id(t): t for t in self.definitions + [d for g in self.groups.values() for d in g]}.values():
            self._respell_tool(t)

    def __bool__(self):
        return bool(self.definitions)

    def _build(self, described):
        notes = []
        for info in described:
            app = info["name"]
            tools = falkencli.listed(info["tools"])
            offered = [(t["name"], t.get("description", ""), *falkencli.schema(t)) for t in tools]
            offered.append(("undo", falkencli.HOST_COMMANDS["undo"].format(app=app), {}, [], None))
            if any((t.get("_meta") or {}).get("falken/view") for t in tools):
                offered.append(("hide", falkencli.HOST_COMMANDS["hide"].format(app=app), {}, [], None))
            mine = []
            for capability, description, props, required, text in offered:
                name = f"{app}_{capability}"
                # (a name no provider would take, or one of the chat's own tools: left to the osyr command)
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) or name in self.own or name in self.tools:
                    continue
                self.tools[name] = (app, capability, text, list(required), list(props))
                if any(t["name"] == capability and (t.get("annotations") or {}).get("openWorldHint") for t in tools):
                    self.open_world.add(name)
                for t in tools:
                    hints, meta = t.get("annotations") or {}, t.get("_meta") or {}
                    if (t["name"] != capability or not hints.get("readOnlyHint") or hints.get("openWorldHint")
                            or meta.get("falken/view")):
                        continue
                    if hints.get("idempotentHint"):
                        self.quiet.add(name)
                    elif not required:
                        self.quiet_bare.add(name)
                mine.append((capability, " ".join(description.split()), list(required), {
                    p: {k: v for k, v in spec.items() if k in ("type", "description", "enum")} for p, spec in props.items()}))
            # (one tool for the application, unless its name is taken or a capability has an 'action' of its own)
            if (self.form == "one" and mine and re.fullmatch(r"[A-Za-z0-9-]{1,64}", app) and app not in self.own
                    and not any("action" in props for *_, props in mine)):
                self.one[app] = [capability for capability, *_ in mine]
                self.definitions.append(one_tool(app, info.get("description") or "", mine))
            else:
                defs = [{"type": "function", "function": {
                    "name": f"{app}_{capability}", "description": description,
                    "parameters": {"type": "object", "required": required, "properties": props}}}
                    for capability, description, required, props in mine]
                stub = f"use_{app}"
                if (self.form in ("named", "choose", "fixed") and defs and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", stub)
                        and stub not in self.own):
                    about = " ".join((info.get("description") or app).split()).rstrip(".")
                    if app in ALSO_CALLED and ALSO_CALLED[app] not in about.lower():
                        about = re.sub(r"^([^:;,.(]+)", lambda m: f"{m.group(1)} ({ALSO_CALLED[app]})", about, count=1)
                    self.groups[app], self.stubs[stub], self.about[app] = defs, app, about
                    self.definitions.append({"type": "function", "function": {
                        "name": stub, "description": (about[:1].upper() + about[1:] + f". Call first: gives the "
                                                      f"{app}_... tools."),
                        "parameters": {"type": "object", "properties": {}}}})
                else:
                    self.definitions.extend(defs)
            if info.get("instructions"):
                notes.append(f"About {app}: " + " ".join(info["instructions"].split()))
                self.app_notes[app] = notes[-1]
        if self.form == "fixed" and self.stubs and APP_CALL not in self.own:
            example = next(iter(self.groups.values()))[0]["function"]["name"]
            self.definitions.append({"type": "function", "function": {
                "name": APP_CALL,
                "description": ("Run one of an application's tools, as its use_<application> tool listed them: the "
                                "tool's name and its arguments. When the application's tools are not listed above in "
                                "this conversation, call its use_<application> tool first."),
                "parameters": {"type": "object", "required": ["tool", "args"], "properties": {
                    "tool": {"type": "string", "description": f"the tool's name, e.g. {example}"},
                    "args": {"type": "object", "description": "its arguments, with the names the list gives"}}}}})
        return notes

    def listing(self, app, names=None):
        """An application's tools as use_<app> gives them in its result under "fixed" (names: only these):
        what the model would have read in the tool list, written in the conversation instead."""
        out = []
        for d in self.groups.get(app, ()):
            f = d["function"]
            if names is None or f["name"] in names:
                out.append({"name": f["name"], "description": f.get("description", ""),
                            "parameters": f.get("parameters") or {}})
        return out

    def is_quiet(self, name, args=None):
        """Does this call only read what the person keeps, changing nothing? A quiet tool, or a quiet_bare one called
        with no argument that says anything (browser_tabs alone lists; with switch, close or screen it acts)."""
        if name in self.quiet:
            return True
        return name in self.quiet_bare and not any(
            v not in (None, False, "", 0, [], {}) for v in (args if isinstance(args, dict) else {}).values())

    def runnable(self):
        """The tools an app_call may run: those of the applications that have a use_<app>."""
        return {n for n, v in self.tools.items() if v[0] in self.groups}

    def resolve(self, tool, app=None):
        """The application tool an app_call names: 'notes_find', 'notes.find', or 'find' with app='notes'
        (None when there is no such tool). The rule is appcall's, shared with the checker and the summary."""
        found = appcall.resolve({"tool": tool, "app": app, "args": {}}, self.runnable())
        return found[0] if found else None

    def named_tools(self, hint):
        """The application tools a hint names ('mail.draft' as the model reads it, mail_draft), in order."""
        found = []
        if self.spell and isinstance(hint, str):
            for m in self.spell.finditer(hint):
                found.append("_".join(m.group(0).split(".", 1)))
            for m in re.finditer(r"(?<![\w.])([A-Za-z0-9-]+_[A-Za-z0-9_-]+)", hint):
                found.append(m.group(1))
        return [n for n in dict.fromkeys(found) if n in self.tools and self.tools[n][0] in self.groups]

    def spelled(self, app, capability):
        """A capability as the model was given it: its tool (notes_show) or its application's tool with
        the action (notes action=show)."""
        return f"{app} action={capability}" if app in self.one else f"{app}_{capability}"

    def tool_names(self, text):
        return self.spell.sub(lambda m: self.spelled(*m.group(0).split(".", 1)), text) if self.spell and isinstance(text, str) else text

    def _respell_tool(self, t):
        """A capability named in a tool's description or a parameter's ('copy it from notes.get') as the model's tool."""
        f = t["function"]
        f["description"] = self.tool_names(f.get("description"))
        for prop in (f.get("parameters") or {}).get("properties", {}).values():
            if isinstance(prop, dict) and "description" in prop:
                prop["description"] = self.tool_names(prop["description"])

    def tools_for(self, name):
        """" (notes_find)": the tools the installed applications have for something; the chat itself
        knows no application."""
        # (what the user keeps, searched: a tool that reads the open world, as the browser's find of a page, is not one)
        found = [self.spelled(v[0], v[1]) for n, v in self.tools.items() if v[1] == name and n not in self.open_world]
        return " (" + ", ".join(found) + ")" if found else ""

    def prompt_text(self, phone=False):
        """The system prompt's paragraph about the applications ('' without any). Its wording is the
        laptop's: it names the files tools, write, the shell, look and OSYR's help, which the laptop's chat
        has. phone=True leaves those sentences out (the phone has none of them) and keeps the rest word for
        word."""
        if not self:
            return ""
        laptop = not phone
        # (The order of these sentences is measured, 4 Dec 2026: with the one about files moved to the end, the 4B
        # read a note out when asked to show it and the 35B looked in the notes for a list kept in a file.)
        return (
            (" The user's applications have tools of their own, named after them ("
             + ", ".join(sorted({v[0] + "_..." for v in self.tools.values()})) + ")."
             + ((" An application whose tools you do not have yet is given as use_<application>: call it "
                 "first and its tools are given to you." if self.form != "fixed"
                 else " Each application is opened with use_<application>: call it first, and its answer lists that "
                 "application's tools; run them with app_call (tool: the tool's name, args: its arguments). Once "
                 "listed in this conversation, they stay yours.")
                if self.stubs else "")
             if not self.one else
             " Each of the user's applications has a tool named after it (" + ", ".join(sorted(self.one))
             + "): give it the action and that action's values.") + " The user never opens an "
            "application: they dictate and you do the work with its tools, like a secretary."
            + (" What an application "
               "keeps is never read or changed with the files commands, write, the shell or look. But a file or a "
               "folder the user names (Documents/list.txt, 'the file ...', 'a document', 'somewhere in my files') is "
               "not an application's: work on it with the files tools (files_find, files_list, files_read), write, edit and the shell, as always, and "
               "do not look for it in the applications." if laptop else "")
            + " For what the user asks you to note or write down, or to put "
            "on a list, when they name no file, use the application that keeps it, in their own words; the "
            "remember tool is only for 'remember that ...'. For something of the user's that you do not know (a "
            "number, a code, a date, an appointment, anything they may have written down), when they name no "
            "file, search the applications first" + self.tools_for("find") + (": never the shell or look," if laptop else ",")
            + " and do not "
            "say you do not know before searching. When they ask to see something of an application, or that you "
            "show it or open it, put it on their screen" + self.tools_for("show") + ": telling it is not showing it. "
            "When they ask what it says, tell it in words."
            + (" When they ask about the applications themselves "
               "(what they are, what Falken is, what you can do with them), that is OSYR's help, not something of "
               "theirs to search for: osyr doc falken." if laptop else "")
            + "".join(" " + n for app, n in self.app_notes.items() if app not in self.groups))

    def notes_for(self, opened):
        """The notes of these open applications, for the system prompt. Under "named" and "choose" an
        application's note comes with its tools (9 Dec 2026: the fifteen notes were some 1,100 tokens of
        every fixed prompt, for applications whose tools the model did not have); under "each" and "one"
        they are all in prompt_text already. Under "fixed" none is asked for here (Agent.noted): use_<app>
        gives the note with the tools (Agent.open_listing), so that the system prompt never changes."""
        return "".join(" " + self.app_notes[app] for app in sorted(opened or ()) if app in self.groups
                       and app in self.app_notes)

    def apps_named(self, text, names=None):
        """The applications whose name the user wrote ('the agenda', 'my notes'). names: application -> the words
        that name it (in every language, without accents: core.APP_WORDS), which then stand for its id and its id
        without the s (so "news" is not named by "a new note"); a word with a space is a phrase, and the phrases
        in its 'traps' (compiled patterns) are taken out of the text first ("la carte bancaire"). Its 'parts'
        also name an application as the end of a longer word (German compounds: "Leuchtturmfoto"), but for the
        words in its 'part_traps' ("Alufolie").
        A web address names the browser, and its own words name nothing: "what does http://site/weather say" is
        a page to read, not Weather's (11 Dec 2026: the 4B, given Weather's tools for the address's path, called
        weather_now with the address as the place and never opened the page)."""
        found = set()
        if "browser" in self.groups and asks_for_page(text):
            found.add("browser")
        text = WEB_ADDRESS.sub(" ", str(text))
        text = "".join(c for c in unicodedata.normalize("NFD", str(text).lower()) if unicodedata.category(c) != "Mn")
        for trap in getattr(names, "traps", ()):
            text = trap.sub(" ", text)
        words = set(re.findall(r"\w+", text))
        spaced = " " + " ".join(re.findall(r"[^\W_]+", text)) + " "

        parts, part_traps = getattr(names, "parts", {}), getattr(names, "part_traps", set())
        long_words = [w for w in words if w not in part_traps]

        def named(app):
            given = (names or {}).get(app) or {app, app.rstrip("s")}
            # (a German compound ends with the word: "Leuchtturmfoto"; at least three letters before it)
            return bool(words & given) or any(f" {w} " in spaced for w in given if " " in w) or any(
                len(w) >= len(p) + 3 and w.endswith(p) for p in parts.get(app, ()) for w in long_words)
        return found | {app for app in self.groups if named(app)}

    def opened_by(self, hint):
        """Under "named" and "choose": the applications an answer's hint sends the model to ("look in the
        notes: notes_find"), to be opened, so their tools are there in the next request (run ab1: the 4B,
        told "it is not in the agenda", never opened the notes where the fact was)."""
        found = set()
        if self.form in ("named", "choose", "fixed") and self.spell and isinstance(hint, str):
            for m in self.spell.finditer(hint):
                found.add(m.group(0).split(".", 1)[0])
            for name, app in self.stubs.items():
                if re.search(rf"(?<![\w.]){re.escape(app)}_\w", hint):
                    found.add(app)
        return found


def one_tool(app, about, actions):
    """An application as one tool: each capability is a value of 'action', on a line of the
    description with the values it takes ([optional]), and the parameters are all of theirs."""
    lines, props = [], {}
    for capability, description, required, given in actions:
        values = " ".join(p if p in required else f"[{p}]" for p in given)
        lines.append(f"- {capability}{' ' + values if values else ''}: {description}".rstrip(": "))
        for p, spec in given.items():
            if p not in props:
                props[p] = dict(spec)
            elif props[p].get("type") != spec.get("type") or props[p].get("enum") != spec.get("enum"):
                # the same name with another kind in another action ('part': a number, or several as '2, 4')
                props[p]["type"] = "string"
                props[p].pop("enum", None)
    about = " ".join(about.split()).rstrip(".")
    head = (about[:1].upper() + about[1:] + ". " if about else "") + "Give the action and its values:"
    return {"type": "function", "function": {
        "name": app, "description": head + "\n" + "\n".join(lines),
        "parameters": {"type": "object", "required": ["action"], "properties": {
            "action": {"type": "string", "enum": [capability for capability, *_ in actions]}, **props}}}}
