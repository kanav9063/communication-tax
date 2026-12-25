"""Replay the upstream persona assignment, never a user answer or outcome.

A design audit of the former scheduling seed on the proposed grid. This does not
relabel historical trials. The actor and solver never receive a request.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from comtax import customer
from comtax.adapters.tau import tasks
from comtax.ledger import digest
from comtax.plan import ROOT, STUDY, TASKS, cells, episode, require


def check(limit):
    from loguru import logger
    from tau2.data_model.simulation import TextRunConfig
    from tau2.multilingual.runtime import pin_language_artifacts, resolve_task

    logger.remove()
    result = {}
    lookup = json.loads((ROOT.parent / "experiments/telecom/tasks.json").read_text())
    for s in customer.SETTINGS:
        bank = s == "bank"
        cfg = TextRunConfig(
            domain="banking_knowledge" if bank else "telecom",
            agent="llm_agent",
            llm_agent="openai/unused",
            llm_user="openai/" + STUDY["simulator"]["endpoint"],
            seed=customer.PERSONA_SEED,
            retrieval_config="bm25_grep" if bank else None,
        )
        pack = pin_language_artifacts(cfg)
        counts = Counter()
        ids = sorted({c["model"] for c in cells() if c["setting"] == s})
        for task in TASKS[s][: limit or None]:
            native = tasks(bank)[task if bank else lookup[task]]

            def fingerprint(seed):
                user = resolve_task(pack, native, seed).persona
                require(user is not None, "Unresolved persona")
                return digest(user.model_dump(mode="json"))

            for repeat in (1, 2):
                rows = {model: episode(s, model, "base", task, repeat) for model in ids}
                original = {m: fingerprint(v["seed"]) for m, v in rows.items()}
                selected = {m: fingerprint(customer.PERSONA_SEED) for m in ids}
                counts["task_repeats"] += 1
                counts["different_original"] += int(len(set(original.values())) > 1)
                counts["different_gemma_haiku"] += int(original["gemma"] != original["haiku"])
                counts["different_after"] += int(len(set(selected.values())) > 1)
        result[s] = dict(counts)
        require(not counts["different_after"], "Model affected persona selection")
    return dict(
        settings=result,
        scope="Design audit only. Re-evaluated the previous configuration seed with the native language pack over proposed task and repeat IDs. Counts compare assigned persona configurations, not behavior or performance. Telecom manuals share the same tasks. See customers.json and the independent fresh constructions for the frozen setup.",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--one", action="store_true")
    a = p.parse_args()
    result = check(1 if a.one else 0)
    with a.output.open("x") as f:
        f.write(json.dumps(result, sort_keys=True, indent=2) + "\n")
    print(result["settings"])
