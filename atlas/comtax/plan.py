"""The study manifest is the sole source for assignment, export and the website."""

import csv
import itertools
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import optional_style
from .ledger import digest

ROOT = Path(__file__).resolve().parents[1]
C = ROOT / "catalog"


def read(name):
    return json.loads((C / name).read_text())


def rows(name):
    return list(csv.DictReader((C / name).open(encoding="utf-8")))


STUDY = read("study.json")
MODELS = {r["id"]: r for r in STUDY["models"]}
SETTINGS = {r["id"]: r for r in STUDY["settings"]}
ARMS = {r["id"]: r for r in read("prompts.json")}
optional_style.load(ARMS)
SPLITS = {i: k for k, ids in read("car-splits.json").items() for i in ids}
TASKS = defaultdict(list)
for r in rows("matrix_tasks.csv"):
    TASKS[r["setting"]].append(r["task_id"])
for k in TASKS:
    TASKS[k].sort()


def require(cond, msg):
    if not cond:
        raise ValueError(msg)


def paired(ids):
    return [x for k in ids for x in (k, k + "-silent")]


CORE = ["base", "spell"] + paired(STUDY["core"])
EXTRA = paired(STUDY["extensions"])


def route(a):
    if a == "base":
        return "No rule"
    if a == "spell":
        return "Spelling"
    if a == "shamspell":
        return "Sham spelling"
    if a.endswith("-silent"):
        return "Silent"
    if a.endswith("-sham"):
        return "Sham Told"
    if a.endswith("-told"):
        return "Told"
    return "Direct"


def prompt(a, s):
    """Exact per-environment version. No generic customer-service label for code or SQL."""
    p = dict(ARMS[a])
    if p["editor_prompt"] and s not in ["published", "revised", "bank"]:
        old = "It is from a customer-service agent to a customer."
        if old in p["editor_prompt"]:
            p["editor_prompt"] = p["editor_prompt"].replace(
                old, "It is from an assistant to a user."
            )
            p["source"] += " · role-neutral v2"
    return p


def wave(s, m, a):
    if m in ["haiku", "gemma"]:
        if a in CORE or (s == "published" and a in STUDY["notices"]):
            return "P0"
        if s in STUDY["extrasOn"] and a in EXTRA:
            return "P2"
    elif m in MODELS and s == "published" and a in CORE:
        return "P1"
    return None


def method(s, a):
    return "conditional" if not SETTINGS[s]["feedback"] and a.endswith("-silent") else "solver"


def cells():
    for s, m, a in itertools.product(SETTINGS, MODELS, CORE + STUDY["notices"] + EXTRA):
        w = wave(s, m, a)
        if w:
            yield dict(
                cell=f"{s}.{m}.{a}",
                wave=w,
                setting=s,
                model=m,
                arm=a,
                route=route(a),
                method=method(s, a),
                n=len(TASKS[s]),
                prompt_hash=optional_style.expected(prompt(a, s), s),
            )


def key(s, m, a, t, r):
    # Ordinal in the immutable sorted task pool. Store the actual native alias as well.
    return f"{s}.{m}.{a}.{TASKS[s].index(t) + 1:03d}.{r}"


def episode(s, m, a, t, r):
    w = wave(s, m, a)
    require(
        w and t in TASKS[s] and type(r) is int and 1 <= r <= STUDY["repeats"],
        "Unscheduled experiment",
    )
    prefix = f"{s}.{m}.{a}"
    pair = SETTINGS[s]["group"] + "/" + t
    block = [STUDY["orderingSeed"], pair, m, r]
    return dict(
        run=key(s, m, a, t, r),
        cell=prefix,
        setting=s,
        model=m,
        arm=a,
        task=t,
        repeat=r,
        wave=w,
        split=SPLITS.get(t) if s == "car" else None,
        unit=pair,
        method=method(s, a),
        parent=key(s, m, "base", t, r) if method(s, a) == "conditional" else None,
        seed=int(digest(block)[:8], 16) % 2147483647,
        prompt_hash=optional_style.expected(prompt(a, s), s),
    )


def by_id(run):
    s, m, a, o, r = run.split(".")
    v = episode(s, m, a, TASKS[s][int(o) - 1], int(r))
    require(v["run"] == run, "Noncanonical run ID")
    return v


def schedule():
    """Interleave models and rotate conditions inside matched blocks, deterministic by design."""
    blocks = defaultdict(list)
    for c in cells():
        for t in TASKS[c["setting"]]:
            for r in range(1, STUDY["repeats"] + 1):
                v = episode(c["setting"], c["model"], c["arm"], t, r)
                k = (r, c["wave"], c["setting"], c["model"], t)
                blocks[k].append(v)
    for b in sorted(
        blocks, key=lambda b: (b[0], int(b[1] == "P2"), digest([STUDY["orderingSeed"], b]))
    ):
        for e in sorted(
            blocks[b], key=lambda e: (e["method"] == "conditional", digest([e["seed"], e["arm"]]))
        ):
            yield e


def fingerprint():
    return digest(
        dict(
            study=STUDY,
            rows=list(cells()),
            tasks=TASKS,
            sources=read("source-receipt.json"),
            splits=SPLITS,
            release="comtax-v2.1",
        )
    )


def verify():
    require(len(ARMS) == len(read("prompts.json")) == 47, "Wrong arm set")
    require(len(MODELS) == 6 and len(SETTINGS) == 10, "Model or task drift")
    require(set(TASKS) == set(SETTINGS), "Missing pool")
    for s, d in SETTINGS.items():
        require(len(TASKS[s]) == len(set(TASKS[s])) == d["n"], f"Bad task pool {s}")
        require(
            read("source-receipt.json")["settings"][s]["n"] == d["n"], "Pool does not match receipt"
        )
    require(
        TASKS["published"] == TASKS["revised"]
        and TASKS["sql"] == TASKS["hil"]
        and TASKS["verified"] == TASKS["dialogue"] == TASKS["opening"],
        "Paired task mismatch",
    )
    require(set(SPLITS) == set(TASKS["car"]), "Missing CAR split")
    require(set(ARMS) == set(CORE + EXTRA + STUDY["notices"]), "Missing condition")
    require(len({c["cell"] for c in cells()}) == 570, "Coverage drift")
    for a in STUDY["core"] + STUDY["extensions"]:
        require(ARMS[a]["instruction"] and ARMS[a + "-silent"]["editor_prompt"], "Missing pair")
        require(
            not any(ARMS[a + "-silent"][k] for k in ("reminder", "instruction", "announcement")),
            "Silent leak",
        )
    for a in ["plain", "cap10"]:
        require(
            ARMS[a + "-told"]["announcement"] == ARMS[a + "-sham"]["announcement"]
            and ARMS[a + "-told"]["editor_prompt"] == ARMS[a + "-silent"]["editor_prompt"],
            "Control mismatch",
        )
    seen = set()
    counts = Counter()
    for v in schedule():
        require(v["run"] not in seen, "Duplicate run")
        require(not v["parent"] or v["parent"] in seen, "Conditional edit before reference")
        seen.add(v["run"])
        counts[v["wave"], v["method"]] += 1
    require(
        counts
        == {
            ("P0", "solver"): 40976,
            ("P0", "conditional"): 4104,
            ("P1", "solver"): 17248,
            ("P2", "solver"): 36008,
            ("P2", "conditional"): 2520,
        },
        "Schedule drift",
    )
    return dict(
        plan=fingerprint(),
        cells=570,
        comparisons=len(seen),
        **{a + "_" + b: n for (a, b), n in sorted(counts.items())},
    )


def export(where):
    from .customer import export_fields

    where = Path(where)
    where.mkdir(parents=True, exist_ok=True)
    checks = verify()
    for name, iterator in (("matrix", cells()), ("schedule", schedule())):
        with (where / (name + ".csv")).open("w", newline="") as f:
            for i, row in enumerate(iterator):
                if name == "schedule":
                    row = {**row, **export_fields(row)}
                if not i:
                    w = csv.DictWriter(f, row.keys())
                    w.writeheader()
                w.writerow(row)
    (where / "receipt.json").write_text(json.dumps(checks, indent=2) + "\n")
    return checks


if __name__ == "__main__":
    import sys

    print(json.dumps(export(sys.argv[1]) if len(sys.argv) > 1 else verify(), indent=2))
