"""Worker allocation compressed by matched task block. No authority to launch jobs."""

from functools import lru_cache

from .ledger import digest
from .plan import STUDY, TASKS, cells, read, require


def encode(owners):
    """A digit is the assigned worker for one repeat, in the frozen task order."""
    return {
        s + "." + m: [
            "".join(str(owners[s, m, t, r]) for r in range(1, STUDY["repeats"] + 1))
            for t in TASKS[s]
        ]
        for s, m in sorted(set((c["setting"], c["model"]) for c in cells()))
    }


@lru_cache(maxsize=1)
def table():
    d = read("blocks.json")
    keys = {x["setting"] + "." + x["model"] for x in cells()}
    require(set(d) == keys, "Missing worker assignments")
    for name, slots in d.items():
        require(len(slots) == len(TASKS[name.split(".")[0]]), "Task placement count")
        require(
            all(
                type(s) is str
                and len(s) == STUDY["repeats"]
                and set(s) <= set("2345")
                and len(set(s)) == len(s)
                for s in slots
            ),
            "Invalid or repeated worker",
        )
    require(
        sum(len(s) for v in d.values() for s in v) == read("checks/placement.json")["blocks"],
        "Worker placement size drift",
    )
    return d


def worker_for(row):
    s, m, t, r = row["setting"], row["model"], row["task"], row["repeat"]
    return int(table()[s + "." + m][TASKS[s].index(t)][r - 1])


def validate_map(rows):
    owners = {}
    for row in rows:
        ident = row["run"]
        require(ident not in owners, "Repeated run")
        owners[ident] = worker_for(row)
        if row["parent"]:
            require(
                owners.get(row["parent"]) == owners[ident],
                "Conditional edit on wrong host or before source",
            )
    require(digest(owners) == read("checks/placement.json")["map_hash"], "Unexpected worker map")
    return len(owners)
