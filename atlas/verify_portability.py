"""Verify that a relocated copy of each SQL definition retains its identity.
The alternate roots are synthetic. No edits to native files and no model calls.
"""

import json
import sys
from collections import Counter
from copy import deepcopy
from pathlib import Path

from comtax.adapters.sql import bind
from comtax.identity import pin
from comtax.ledger import digest
from comtax.plan import episode, require
from comtax.sql_catalog import archived, canonical, registry


def verify(root):
    items = registry(root)
    require(items == archived(root), "Archived definitions differ")
    counts = Counter()
    for t, r in items.items():
        clone = deepcopy(r)
        for area in ["env", "problem_statement"]:
            for k, v in clone[area].items():
                if k.endswith("_path") and v:
                    clone[area][k] = "/portable/workspace/" + v
        require(canonical(clone) == r, "Relocation failed")
        counts["moved"] += 1
        for k in ("sql", "hil"):
            row = episode(k, "gemma", "base", t, 1)
            ident = bind(row, root).identity
            require(
                pin(row, ident) == pin(row, dict(ident, record=digest(canonical(clone)))),
                "Moved source failed",
            )
            for key in ("question", "ground_truth_query", "expected_sorted"):
                other = deepcopy(clone)
                other["problem_statement"][key] = "invalid"
                try:
                    pin(row, dict(ident, record=digest(canonical(other))))
                except ValueError:
                    counts[key] += 1
                else:
                    raise AssertionError("Changed question or grader accepted")
            for name in ident["files"]:
                try:
                    pin(row, dict(ident, files={**ident["files"], name: "a" * 64}))
                except ValueError:
                    counts["changed_file"] += 1
                else:
                    raise AssertionError("Changed database or metadata accepted")
        wrong = deepcopy(clone)
        wrong["env"]["base_db_path"] = "/another/other/" + Path(clone["env"]["base_db_path"]).name
        try:
            canonical(wrong)
        except ValueError:
            counts["wrong_folder"] += 1
        else:
            raise AssertionError("Cross-task path accepted")
    return dict(
        canonical_id=digest(items),
        counts=dict(counts),
        modes=2,
        scope="Relocated path prefixes accepted. Mutated definitions and file fingerprints refused.",
    )


if __name__ == "__main__":
    result = verify(Path(sys.argv[1]))
    Path(sys.argv[2]).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(result)
