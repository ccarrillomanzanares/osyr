"""OSYR's agent as a library: the same rules for every program that talks to the person.

Used by osyr-chat (the laptop's terminal chat) and meant for the phone's app (osyr-mobile, decision D1
of its plan, 7 Dec 2026): one copy of the tools built from the Falken applications, of who is asked
and when, of what comes from outside, of what a remote provider may read, and of the turn itself.

    apps.py   the applications as the model's tools, and the system prompt's paragraph about them
    rules.py  what needs nobody to ask: outside content, a capability's declarations, sealed()
    core.py   Agent (a turn, the provider, the applications' calls, the questions), Session, Context
    ui.py     UI: what the core needs from whoever shows the chat (lines, questions, events, the voice)

Standard library only, and nothing that needs a terminal: it imports on any CPython 3.11 or later,
the phone's included. Paths come from HOME and the XDG variables, as the rest of osyr's library.

    from osyr import agent
    apps = agent.Applications(form="named")
    me = agent.Agent(MyUI(), apps, system=SYSTEM + apps.prompt_text(),
                     tools=apps.definitions + [agent.remember_tool(bool(apps))])
    sess = me.session(provider)            # provider: osyr.ai.provider()
    messages = [{"role": "system", "content": me.system}]
    me.turn(messages, sess, "note that the dentist is on Tuesday")
"""
from .apps import Applications, one_tool  # noqa: F401
from .core import Agent, Context, Session, remember_tool  # noqa: F401
from .rules import OUTSIDE_NOTE, declined, falken_outside, sealed  # noqa: F401
from .ui import UI, BargeIn, Bold, clean  # noqa: F401
