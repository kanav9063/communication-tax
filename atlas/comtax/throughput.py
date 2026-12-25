"""Cross-check the pooled forecast against actual assignments and stage boundaries.
A duration is a workload estimate. Quotas are demand unless independently supplied.
"""

import json
from collections import Counter

from .forecast import P, forecast, resource_check
from .placement import table
from .plan import SETTINGS, cells, prompt, read, require


def timeline(scenario="planning"):
    knobs = {**P["knobs"], **P["scenarios"][scenario]}
    assignment = table()
    placements = read("checks/placement.json")
    groups = Counter()
    inventory = Counter()
    for c in cells():
        setting = c["setting"]
        model = c["model"]
        is_solve = c["method"] == "solver"
        is_car = setting == "car"
        repo = SETTINGS[setting]["coding"]
        arm = prompt(c["arm"], setting)
        job = P["jobs"]["repository" if repo else "standard"]
        edits = (
            (1 if not is_solve else 4 if setting == "hil" else job["edits"])
            if arm["editor_prompt"]
            else 0
        )
        solve = (
            knobs["minutes"] * 60 if repo else knobs["seconds"] + knobs["carStartup"] * int(is_car)
        )
        base = solve * int(is_solve)
        for codes in assignment[setting + "." + model]:
            for repeat, worker in enumerate(codes, 1):
                if repeat > knobs["rounds"]:
                    continue
                worker = int(worker)
                k = (repeat, c["wave"], worker)
                seconds = base + edits * knobs["editSeconds"]
                groups[k + ("code" if repo and is_solve else "other",)] += seconds
                if is_car:
                    groups[k + ("car",)] += seconds
                inventory[worker, c["method"]] += 1
    active = {
        w["worker"]: {"code": w["code"], "other": w["other"], "car": resource_check(w)["carSlots"]}
        for w in P["resources"]
    }

    def phase(repeats, waves):
        weights = Counter()
        for (r, w, m, lane), n in groups.items():
            if r in repeats and w in waves:
                weights[m, lane] += n
        times = {
            k: n * (1 + knobs["reserve"]) / 3600 / knobs["util"] / active[k[0]][k[1]]
            for k, n in weights.items()
        }
        peak = max(times, key=times.get)
        return dict(
            hours=round(times[peak], 3),
            worker=peak[0],
            lane=peak[1],
            by_worker={
                str(m): round(max((v for (i, _lane), v in times.items() if i == m), default=0), 3)
                for m in active
            },
        )

    waves = ("P0", "P1", "P2")
    repeats = list(range(1, knobs["rounds"] + 1))
    full = phase(repeats, waves)
    rounds = [phase([r], waves) for r in repeats]
    split = [phase([r], g) for r in repeats for g in (("P0", "P1"), ("P2",))]
    pieces = [phase([r], [w]) for r in repeats for w in waves]
    pooled = forecast(scenario)
    if len(repeats) == 2:
        for w in placements["placement"]:
            require(
                all(inventory[w["worker"], key] == w[key] for key in ("solver", "conditional")),
                "Placement mismatch",
            )

    def hours(items):
        return round(knobs["overhead"] + sum(x["hours"] for x in items), 3)

    require(
        abs(
            sum(groups[r, w, m, "code"] for r in repeats for w in waves for m in active)
            * (1 + knobs["reserve"])
            / 3600
            / knobs["util"]
            / pooled["slots"]["repository"]
            - pooled["slotHours"]["repository"]
        )
        < 1e-5,
        "Code load",
    )
    for lane, job in [("other", "standard"), ("car", "car")]:
        value = sum(groups[r, w, m, lane] for r in repeats for w in waves for m in active)
        require(
            abs(
                value * (1 + knobs["reserve"]) / 3600 / knobs["util"] / pooled["slots"][job]
                - pooled["slotHours"][job]
            )
            < 1e-5,
            "Noncode load",
        )
    return dict(
        pooled=round(pooled["wall"], 3),
        assigned=hours([full]),
        repeat_barriers=hours(rounds),
        core_before_extensions=hours(split),
        strict_sequence=hours(pieces),
        peak=full,
        rounds=rounds,
        core=split,
        serial=pieces,
        setup_once=knobs["overhead"],
        map_hash=placements["map_hash"],
    )


if __name__ == "__main__":
    print(json.dumps({k: timeline(k) for k in P["scenarios"]}, indent=2, sort_keys=True))
