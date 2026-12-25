"""Pin complete simulated user prompts in the native τ² runtime. Hashes only.

Exercise two fresh instances per task and setting. Select a different model,
repeat, and routing rule on each. Independently enumerate every scheduled row.
The official persona mechanism remains in use. No model calls.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from comtax import customer
from comtax.identity import pin, tau_identity
from comtax.ledger import digest
from comtax.plan import TASKS, cells, episode, require


def population():
    return [(s, t) for s in customer.SETTINGS for t in TASKS[s]]


def build(total, index, one=False):
    from loguru import logger

    from comtax.adapters.tau import bind

    logger.remove()
    require(1 <= total <= len(population()) and 0 <= index < total, "Invalid shard")
    seen = {}
    for setting, task in population()[index::total]:
        values = []
        for model, arm, repeat in [("gemma", "base", 1), ("haiku", "cap10-silent", 2)]:
            row = episode(setting, model, arm, task, repeat)
            o, t, _ = bind(row)
            pin(row, tau_identity(o, t))
            require(o.seed == customer.trial_seed(row), "Environment did not use trial seed")
            system = o.user.system_prompt
            require(type(system) is str and system.strip(), "Missing user instructions")
            values.append(
                [digest(system), digest(o.agent.system_prompt), digest(o.environment.get_policy())]
            )
        require(values[0] == values[1], "Changed inputs on paired task " + setting + "/" + task)
        seen[setting + "/" + task] = values[0]
        if one:
            break
    return seen


def collect(files):
    hashes = {}
    for path in files:
        data = json.loads(path.read_bytes())
        require(not set(data).intersection(hashes), "Duplicate shard")
        hashes.update(data)
    require(set(hashes) == {s + "/" + t for s, t in population()}, "Incomplete set")
    prompts = {}
    for s, t in population():
        p = hashes[s + "/" + t][0]
        key = customer.key(dict(setting=s, task=t))
        require(prompts.setdefault(key, p) == p, "Customer differed between manuals")
    assignments = {}
    counts = Counter()
    reps = {}
    for c in cells():
        s = c["setting"]
        if s not in customer.SETTINGS:
            continue
        for task in TASKS[s]:
            for repeat in (1, 2):
                row = episode(s, c["model"], c["arm"], task, repeat)
                key = customer.key(row)
                block = (key, repeat)
                seed = customer.trial_seed(row)
                require(
                    assignments.setdefault(block, seed) == seed, "Seed changed across conditions"
                )
                reps.setdefault(key, set()).add(seed)
                require(prompts[key] == hashes[s + "/" + task][0], "Customer changed across arms")
                counts[s] += 1
    require(all(len(v) == 2 for v in reps.values()), "Missing independent trial seeds")
    receipt = dict(schema=customer.SCHEMA, persona_seed=customer.PERSONA_SEED, prompts=prompts)
    report = dict(
        scenarios=len(hashes),
        native_builds=2 * len(hashes),
        locked_users=len(prompts),
        settings=dict(counts),
        planned=sum(counts.values()),
        groups=len(assignments),
        source=digest(hashes),
        frozen=digest(receipt),
        scope="Two fresh native constructions per setting and task. Swapped solver, repeat and condition. Matched user instructions across both manuals. Checked deterministic seed allocation over all applicable rows. No sampling of live replies.",
    )
    return receipt, report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("--shard", nargs=2, type=int, default=[1, 0], metavar=("COUNT", "INDEX"))
    p.add_argument("--one", action="store_true")
    p.add_argument("--collect", nargs="+", type=Path)
    p.add_argument("--write-lock", type=Path)
    a = p.parse_args()
    if a.collect:
        lock, result = collect(a.collect)
        if a.write_lock:
            with a.write_lock.open("x") as f:
                f.write(json.dumps(lock, indent=2, sort_keys=True) + "\n")
        else:
            require(customer.registry() == lock["prompts"], "Unexpected customer instructions")
        print(result)
    else:
        result = build(*a.shard, a.one)
        print("Native user prompt pairs", len(result))
    with a.out.open("x") as f:
        f.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
