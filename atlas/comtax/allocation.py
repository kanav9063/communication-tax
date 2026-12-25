"""Generate an offline worker map. No SSH, model calls or automatic job starts."""

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from .forecast import P, resource_check
from .ledger import digest
from .plan import ARMS, SETTINGS, STUDY, require, schedule, verify


def bundle(s, m, t, r, w):
    # Keep edited text and the source attempt co-located even across waves.
    return (s, m, t, r)


def assignments(rows, machines):
    """Place whole matched blocks. Balance predicted occupancy within each lane.
    Adjacent repeats rotate if there are two eligible workers. CAR needs a larger memory allowance.
    """
    weights = defaultdict(float)
    for row in rows:
        s = row["setting"]
        w = bundle(s, row["model"], row["task"], row["repeat"], row["wave"])
        code = SETTINGS[s]["coding"]
        n = 1 if row["method"] == "conditional" else 5 if code else 4 if s == "hil" else 10
        seconds = (
            0
            if row["method"] == "conditional"
            else 60 * P["knobs"]["minutes"]
            if code
            else P["knobs"]["seconds"]
        )
        if s == "car":
            seconds += P["knobs"]["carStartup"]
        weights[w] += seconds + (
            n * P["knobs"]["editSeconds"] if ARMS[row["arm"]]["editor_prompt"] else 0
        )
    loads = Counter()
    chosen = {}
    # Place CAR first as a subset of non-code slots, then backfill available capacity.
    for key in sorted(
        weights,
        key=lambda k: (k[3], k[0] != "car", -weights[k], digest([STUDY["orderingSeed"], k])),
    ):
        s, m, t, r = key
        lane = "code" if SETTINGS[s]["coding"] else "other"
        slots = {
            d["worker"]: resource_check(d)["carSlots"] if s == "car" else d[lane] for d in machines
        }
        available = [spec for spec in machines if slots[spec["worker"]]]
        require(available, "No eligible worker")
        if r == 2 and len(available) > 1:
            prior = chosen.get((s, m, t, 1))
            available = [d for d in available if d["worker"] != prior]
        selected = "car" if s == "car" else lane
        node = min(
            available,
            key=lambda d: (
                (loads[selected, d["worker"]] + weights[key]) / slots[d["worker"]],
                digest([key, d["worker"]]),
            ),
        )
        wid = node["worker"]
        loads[lane, wid] += weights[key]
        if s == "car":
            loads["car", wid] += weights[key]
        chosen[key] = wid
    return chosen, loads


def map_workers(where):
    from .customer import export_fields

    metrics = verify()
    resources = P["resources"]
    require({m["worker"] for m in resources} == {2, 3, 4, 5}, "Worker list changed")
    rows = list(schedule())
    placed, loads = assignments(rows, resources)
    stats = defaultdict(Counter)
    owners = {}
    where = Path(where)
    where.mkdir(mode=0o700, parents=True, exist_ok=False)
    with (where / "work.csv").open("w", newline="") as f:
        w = csv.DictWriter(
            f, fieldnames=["order", "worker", "plan"] + list(rows[0]) + list(export_fields(rows[0]))
        )
        w.writeheader()
        for order, row in enumerate(rows):
            wid = placed[
                bundle(row["setting"], row["model"], row["task"], row["repeat"], row["wave"])
            ]
            require(row["run"] not in owners, "Duplicate worker assignment")
            owners[row["run"]] = wid
            if row["parent"]:
                require(owners.get(row["parent"]) == wid, "Orphaned text edit")
            if row["setting"] == "car":
                stats[wid]["car"] += 1
            stats[wid][row["wave"]] += 1
            stats[wid][row["method"]] += 1
            stats[wid]["code" if SETTINGS[row["setting"]]["coding"] else "other"] += int(
                row["method"] == "solver"
            )
            stats[wid]["repeat" + str(row["repeat"])] += 1
            w.writerow(
                dict(row, order=order, worker=wid, plan=metrics["plan"], **export_fields(row))
            )
    metrics["map_hash"] = digest(owners)
    metrics["blocks"] = len(placed)
    metrics["placement"] = [
        dict(
            worker=d["worker"],
            **resource_check(d),
            **stats[d["worker"]],
            hours={
                lane: round(loads[lane, d["worker"]] / 3600 / slots, 3) if slots else 0
                for lane, slots in [
                    ("code", d["code"]),
                    ("other", d["other"]),
                    ("car", resource_check(d)["carSlots"]),
                ]
            },
        )
        for d in resources
    ]
    require(
        len(owners) == metrics["comparisons"] and all(v in {2, 3, 4, 5} for v in owners.values()),
        "Map error",
    )
    from .placement import encode

    (where / "blocks.json").write_text(json.dumps(encode(placed), indent=2, sort_keys=True) + "\n")
    (where / "placement.json").write_text(json.dumps(metrics, indent=2, sort_keys=True) + "\n")
    return metrics


if __name__ == "__main__":
    import sys

    print(map_workers(sys.argv[1]))
