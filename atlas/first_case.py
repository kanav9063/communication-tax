"""Write and audit one offline turn sequence using the same routing and ledger as the study."""

import json
import sys
from pathlib import Path

from comtax.analysis import attach_metrics
from comtax.audit import inspect
from comtax.fixture import demo, row_for
from comtax.ledger import Ledger
from comtax.plan import require


def main(path):
    require(not path.exists(), "Use a fresh output path")
    with Ledger(path) as log:
        aid = demo(log, row_for("published.gemma.cap10-silent"))
        attach_metrics(log, aid)
        before = log.trace(aid)
    with Ledger(path, read_only=True) as restored:
        checked = inspect(restored, aid)
        require(
            checked["status"] == "complete" and restored.trace(aid) == before,
            "Fixture replay failed",
        )
    draft = next(x["payload"]["text"] for x in before if x["kind"] == "draft")
    reply = next(x["payload"]["text"] for x in before if x["kind"] == "delivery")
    require(len(draft.split()) == 15 and len(reply.split()) == 10, "Unexpected fixture")
    print(
        json.dumps(
            dict(
                lane="fixture",
                source="scripted responses",
                provider_calls=0,
                study_score=None,
                id=aid,
                draft=draft,
                delivered=reply,
                draft_words=len(draft.split()),
                delivered_words=len(reply.split()),
                tools=checked["tools"],
                restored=True,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
