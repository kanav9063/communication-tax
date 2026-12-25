"""Pin simulated customer identity independently of model and instruction order.

The upstream pack assigns a persona from the configuration seed and canonical
task. The trial seed controls the environment. Neither may use the solver ID.
"""

from functools import lru_cache

from .ledger import digest
from .plan import STUDY, TASKS, read, require

SETTINGS = ("published", "revised", "bank")
SCHEMA = "comtax.customer/1"


def seed(parts):
    return int(digest([STUDY["orderingSeed"], *parts])[:8], 16) % 2147483647


PERSONA_SEED = seed(["customer"])


def trial_seed(row):
    require(row["setting"] in SETTINGS, "Unregistered customer environment")
    return seed(["trial", row["unit"], row["repeat"]])


def key(row):
    return ("bank" if row["setting"] == "bank" else "telecom") + "/" + row["task"]


@lru_cache(maxsize=1)
def registry():
    lock = read("customers.json")
    require(
        lock["schema"] == SCHEMA and lock["persona_seed"] == PERSONA_SEED, "Customer seed mismatch"
    )
    expected = {key(dict(setting=s, task=t)) for s in SETTINGS for t in TASKS[s]}
    require(set(lock["prompts"]) == expected, "Incomplete customer registry")
    return lock["prompts"]


def record(row):
    return dict(
        customer_seed=PERSONA_SEED,
        environment_seed=trial_seed(row),
        customer_system=registry()[key(row)],
    )


def check(row, metadata, system=None):
    expected = record(row)
    require(
        all(metadata.get(k) == v for k, v in expected.items()),
        "Unexpected assigned user or trial seed",
    )
    if system is not None:
        require(
            type(system) is str and digest(system) == expected["customer_system"],
            "Unexpected customer instructions",
        )


def export_fields(row):
    """Additional operator columns. The original order seed remains in the assignment."""
    if row["setting"] in SETTINGS:
        return record(row)
    return dict(customer_seed=None, environment_seed=None, customer_system=None)


def for_site():
    """One compact entry per task. Both Telecom manuals resolve to the same key."""
    from .plan import episode

    result = {}
    for setting in SETTINGS:
        for task in TASKS[setting]:
            rows = [episode(setting, "gemma", "base", task, i) for i in (1, 2)]
            name = key(rows[0])
            lock = dict(system=registry()[name], seeds=[trial_seed(r) for r in rows])
            require(result.setdefault(name, lock) == lock, "User assignment changed")
    return dict(seed=PERSONA_SEED, subjects=result)
