"""Exercise the native τ² loop using only scripted responses and a real database."""

import json
import sys
from pathlib import Path

from loguru import logger

from comtax.adapters.tau import run
from comtax.audit import inspect
from comtax.fixture import call, row_for
from comtax.ledger import Ledger
from comtax.plan import require
from comtax.scripted_wire import WireScript as Script


def one(log, setting, arm, model="gemma", script_class=Script):
    row = row_for(setting + "." + model + "." + arm)
    bank = setting == "bank"
    lookup = (
        call("lookup", "KB_search", query="referral")
        if bank
        else call("lookup", "get_customer_by_id", customer_id="C1001")
    )
    customer = (
        ["Please help me find a policy."]
        if bank
        else ["I cannot send pictures.", [call("phone", "check_status_bar")]]
    )
    customer += ["Thanks.", "###STOP###"]
    script = script_class(
        solver=[[lookup], "Please let me know what you see now.", "Thank you for letting me know."],
        simulator=customer,
        communicator=["What do you see?", "Thanks."],
    )
    aid = run(log, row, script, {"source": "scripted native integration"})
    checked = inspect(log, aid)
    require(checked["status"] == "complete", str(checked))
    native = [e["payload"] for e in log.trace(aid) if e["kind"] == "native"]
    require(
        len(native) == (1 if bank else 2) and not any(e["error"] for e in native),
        "Native tool failure",
    )
    return dict(
        setting=setting,
        arm=arm,
        tools=len(native),
        calls=checked["calls"],
        n_messages=checked["communication"]["eligible"],
    )


if __name__ == "__main__":
    logger.remove()
    root = Path(sys.argv[1])
    with Ledger(root.with_suffix(".sqlite")) as log:
        rows = [one(log, "published", "cap10-silent")]
        if "--all" in sys.argv:
            for setting in ["revised", "bank", "published"]:
                for arm in [
                    "base",
                    "cap10",
                    "cap10-silent",
                    "cap10-told",
                    "cap10-sham",
                    "plain-silent",
                    "anth100-silent",
                ]:
                    if (setting, arm) == ("published", "cap10-silent"):
                        continue
                    if setting != "published" and arm.endswith(("-told", "-sham")):
                        continue
                    rows.append(one(log, setting, arm))
        result = {"cases": rows, "n": len(rows), "external_calls": 0}
        print(len(rows), "native flows")
        root.with_suffix(".json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
