"""Count visible test summaries separately from direct runner invocations.

A solver may pipe a test command through tail, run several commands in one
shell, or print stored output. This is evidence about text returned by the
shell. It cannot prove what revision was tested, or even that a test ran.
"""

import json
import re

from behavior.coding import ANSI, PYTEST, UNIT
from behavior.trace import count, score
from comtax.activity import explicit_test
from comtax.plan import require

RULES = {
    "repo.summary_calls": "Solver shell calls whose output contains a pytest summary with a positive pass or fail count, or a unittest report of one or more tests. Each shell call counts once, even with multiple summaries. Output can be replayed and does not identify the tested revision.",
    "repo.indirect_summaries": "Shell calls with a recognized positive test summary that the original standalone test command filter did not count. Pipelines and commands combined with other steps can qualify. This counts shell outputs, not tests.",
    "repo.any_summary": "At least one solver shell output contains a supported positive test summary. Zero means none was recognized. It cannot establish that the solver did no testing.",
}
RATES = {"repo.any_summary"}


def reported(text):
    clean = ANSI.sub("", text).replace("\r", "\n")
    if any(int(n) > 0 for n in UNIT.findall(clean)):
        return True
    return any(
        int(n) > 0
        for line in PYTEST.findall(clean)
        for n in re.findall(r"(\d+) (?:passed|failed)\b", line)
    )


def output(t, action, diagnostics):
    result = action.result
    if not isinstance(result, dict) or type(result.get("status")) is not int:
        return None
    if result.get("truncated"):
        paths = [
            d["full_output"]
            for i, d in diagnostics
            if action.pos < i < action.end and d.get("source") == "checkout"
        ]
        require(len(paths) == 1 and paths[0] in t.artifacts, "Missing raw checkout output")
        result = json.loads(t.log.fetch(paths[0]))
    if not all(isinstance(result.get(key), str) for key in ("stdout", "stderr")):
        return None
    return result["stdout"] + "\n" + result["stderr"]


def describe(t):
    blank = {k: score(None, []) for k in RULES}
    if t.events[0]["payload"]["meta"].get("identity", {}).get("image") == "scripted":
        return blank
    shells = [a for a in t.actions if a.actor == "solver" and a.name == "run_shell"]
    diagnostic = t.payloads("diagnostic")
    summaries = []
    for a in shells:
        stream = output(t, a, diagnostic)
        if stream is None:
            return blank
        if reported(stream):
            summaries.append(a)
    indirect = [a for a in summaries if not explicit_test(a.args.get("command"))]
    return {
        "repo.summary_calls": count(summaries),
        "repo.indirect_summaries": count(indirect),
        "repo.any_summary": score(int(bool(summaries)), summaries),
    }
