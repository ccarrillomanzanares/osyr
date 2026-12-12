"""OSYR benchmark: which rows of a results.jsonl are a verdict on the model.

A row with "error" (verify.error_verdict: the session or the checker failed) measured nothing: it is not a pass
and not a fail. Every tool that counts results leaves such rows out of every count and rate, and says how many
(12 Dec 2026: bench/report.py did; deadkinds.py, pilot2_gate.py and method_report.py counted them as failures).
"""


def errors(rows):
    """The rows that measured nothing: the session or the checker failed (verify.error_verdict sets "error")."""
    return [r for r in rows if r.get("error")]


def measured(rows):
    """The rows that are a verdict on the model: the others are errors, kept out of every score."""
    return [r for r in rows if not r.get("error")]


def left_out(n, extra="", who=""):
    """The one line each tool prints about the rows it left out (nothing when there were none)."""
    return f"{who}{n} rows left out: the session or the checker failed (errors, not verdicts on the model){extra}" if n else ""
