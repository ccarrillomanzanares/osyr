"""How an app_call (OSYR_APP_TOOLS=fixed, docs/APPS-PLAN.md) is read: the one rule shared by the chat (which runs
it), the saved conversation's summary (memory.call_line) and the benchmark's checker (bench/verify.py, which loads
this file by its path). Nothing else is imported: it must load outside the image too.

    parse(args)          -> (candidates, given), or None when the call is refused (it runs nothing: USAGE)
    resolve(args, known) -> (tool, given), or None; known: the application tools there are
    ran(args, mark)      -> (tool, given) as it ran, from the mark the chat writes on the result ("ran": the
                            tool, or None when refused); with no mark (an older conversation), the likely tool

An app_call is {tool, args}. Lenient in the form: args may come as a JSON text; with no args at all, the
arguments written next to the tool are taken; the tool may be written 'notes.find', or 'find' with app='notes'.
Strict in the rest: args that are null, not an object, or a text that is not a JSON object refuse the call, and
only a tool an application gave runs.
"""
import json

NAME = "app_call"


def parse(args):
    if not isinstance(args, dict):
        return None
    tool = args.get("tool") if args.get("tool") is not None else args.get("name")
    tool = str(tool).strip() if isinstance(tool, (str, int, float)) and not isinstance(tool, bool) else ""
    app = str(args.get("app")).strip() if isinstance(args.get("app"), str) else ""
    if not tool:
        return None
    key = "args" if "args" in args else "arguments" if "arguments" in args else None
    if key is None:
        given = {k: v for k, v in args.items() if k not in ("tool", "name", "app")}
    else:
        given = args[key]
        if isinstance(given, str):
            try:
                given = json.loads(given) if given.strip() else {}
            except ValueError:
                return None
        if not isinstance(given, dict):
            return None
    candidates = [tool]
    if "." in tool:
        candidates.append(tool.replace(".", "_", 1))
    if app:
        candidates.append(f"{app}_{tool}")
    return list(dict.fromkeys(candidates)), given


def resolve(args, known):
    """The tool an app_call runs and its arguments, given the application tools there are (a container of names)."""
    parsed = parse(args)
    if parsed is None:
        return None
    candidates, given = parsed
    name = next((c for c in candidates if c in known), None)
    return (name, given) if name else None


def ran(args, mark=...):
    """(tool, given) of an app_call as it ran, or None when it was refused (it is app_call, with USAGE). mark: the
    "ran" the chat wrote on its result (the tool, or None); ... when there is none: the tool written, with
    'notes.find' and app='notes' + 'find' read as notes_find."""
    parsed = parse(args)
    if parsed is None or mark is None:
        return None
    candidates, given = parsed
    if isinstance(mark, str) and mark:
        return mark, given
    return next((c for c in candidates if "_" in c and "." not in c), candidates[-1]), given
