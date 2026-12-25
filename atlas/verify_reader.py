"""Independently verify every masked transcript against episode-level archive metrics."""

import gzip
import json
import re
import sys
from collections import Counter
from pathlib import Path

from comtax.ledger import check_clean, digest, wire
from comtax.plan import read, require
from comtax.routing import plan_hash
from project_archive import SENSITIVE


def verify(root, verified):
    records = {}
    counts = Counter()
    risks = Counter()
    for code, base in read("checks/legacy.json")["arms"].items():
        raw = gzip.decompress((verified / (code + ".private.json.gz")).read_bytes())
        ref = json.loads(raw)["rows"]
        require(digest(ref) == base["digest"], "Invalid source index")
        files = sorted((root / "private").glob(code + ".*.json"))
        require(len(files) == 20, "Expected 20 transcript packets per condition")
        for i, file in enumerate(files):
            rows = ref[i * 32 : (i + 1) * 32]
            b = file.read_bytes()
            p = json.loads(b)
            part = str(i).zfill(2)
            require(
                wire(p) == b and file.name == code + "." + part + "." + digest(p) + ".json",
                "Changed packet",
            )
            require(
                set(p) == {"schema", "plan", "arm", "part", "rows"}
                and p["plan"] == plan_hash()
                and p["schema"] == "comtax.dialogue/1"
                and p["arm"] == code
                and p["part"] == part,
                "Wrong packet",
            )
            check_clean(p)
            for r, native in zip(p["rows"], rows, strict=True):
                task, trial, sha, events = r
                require([task, trial] == native[:2] and sha == native[-1], "Changed transcript ID")
                actions = Counter()
                lengths = []
                require(
                    events[0][0] == "greeting" and all(e[0] != "greeting" for e in events[1:]),
                    "Invalid opener",
                )
                for e in events:
                    key = e[0]
                    counts[key] += 1
                    require(key in ("tool", "user", "greeting", "reply"), "Unexpected channel")
                    require(len(e) == (5 if key == "reply" else 2), "Unexpected fields")
                    if key == "tool":
                        actions[e[1]] += 1
                        continue
                    for t in (e[1], e[3] if key == "reply" else None):
                        if t is None:
                            continue
                        require(isinstance(t, str) and t.strip(), "Empty view")
                        if SENSITIVE.search(t):
                            risks["identifier"] += 1
                        # A list of prices can contain seven digits across different amounts.
                        # Treat currency symbols as boundaries, then check each amount individually.
                        if re.search(r"(?:[\d][^a-zA-Z\n\d$]{0,5}){7,}", t):
                            risks["digits"] += 1
                        if "[masked]" in t:
                            counts["masked_strings"] += 1
                        elif key == "reply":
                            require(len(t.split()) == e[2 if t == e[1] else 4], "Word count drift")
                    if key == "reply":
                        lengths.append(e[2])
                        counts["changed"] += int(e[3] is not None)
                require(
                    lengths == native[4] and dict(actions) == native[5], "Action or length mismatch"
                )
                counts["episodes"] += 1
            records[code + "." + part] = digest(p)
    print(dict(counts), dict(risks))
    require(
        not risks and len(records) == 320 and counts["episodes"] == 9856, "Review projection flags"
    )
    return dict(counts=dict(counts), schema="comtax.dialogue/1", packets=records)


if __name__ == "__main__":
    r = verify(Path(sys.argv[1]), Path(sys.argv[2]))
    with Path(sys.argv[3]).open("x") as f:
        json.dump(r, f, indent=2, sort_keys=True)
