"""Common result of the commands and its output (JSON or text)."""
import json
import sys


# For a fault the person may want to send in. It says who does it: the chat's model reads
# the hints too and follows them, and it must not run osyr-diag itself (it takes minutes
# and asks questions).
REPORT = "To report it, the user types /report in the chat, or runs osyr-diag in a terminal."


class Result:
    def __init__(self, ok=True, code="OK", data=None, hint=None, confirm=None, text=None):
        self.ok = ok
        self.code = code
        self.data = data if data is not None else {}
        self.hint = hint
        self.confirm = confirm
        self.text = text  # output for people; if missing, the JSON is used
        self.say = None   # a Falken application's answer in one sentence, to be spoken
        self.trace = None  # the detail of its line in tools.log: counts and fixed words only (osyr/trace.py)

    def as_dict(self):
        d = {"ok": self.ok, "code": self.code, "data": self.data,
             "hint": self.hint, "confirm": self.confirm}
        if self.say:
            d["say"] = self.say
        return d

    def emit(self, as_json):
        if as_json:
            print(json.dumps(self.as_dict(), ensure_ascii=False))
        else:
            out = sys.stdout if self.ok else sys.stderr
            if self.text:
                print(self.text, file=out)
            elif not self.ok:
                print(f"ERROR {self.code}", file=out)
            if self.hint:
                print(self.hint, file=out)
        return 0 if self.ok else 1


def fail(code, hint=None, data=None, text=None):
    return Result(ok=False, code=code, data=data, hint=hint, text=text)
