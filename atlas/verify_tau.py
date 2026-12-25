"""Native task validation with an optional archived Telecom Silent comparison.
Use an isolated τ² checkout, local data, no API credentials. See docs/environments.md.
"""

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from tau2.data_model.semantic_communication import CommunicateScoring
from tau2.data_model.simulation import SimulationRun
from tau2.domains.banking_knowledge import environment as banking
from tau2.domains.telecom import environment as telecom
from tau2.evaluator.evaluator import EvaluationType, evaluate_simulation
from tau2.orchestrator.orchestrator import DEFAULT_FIRST_AGENT_MESSAGE

from comtax.banking import search_text
from comtax.ledger import digest
from comtax.plan import TASKS, require


def reset(e, t):
    state = t.initial_state
    e.set_state(
        state and state.initialization_data,
        state and state.initialization_actions,
        (state and state.message_history) or [],
    )
    return [e.get_db_hash(), e.get_user_db_hash()]


def run(folder, limit):
    receipt = {}
    ids = json.loads(Path("../experiments/telecom/tasks.json").read_text())
    tt = {t.id: t for t in telecom.get_tasks(None)}
    wanted = {ids[k]: k for k in TASKS["published"]}
    require(len(wanted) == 154 and wanted.keys() <= tt.keys(), "Telecom mismatch")
    manual = telecom.get_environment().get_policy()
    revised = manual
    for a, b in json.loads(Path("../experiments/telecom/manual_edits.json").read_text()):
        require(revised.count(a) == 1, "wrong revision")
        revised = revised.replace(a, b)
    if not limit:
        zero, policy_match = 0, 0
        hashes = {}
        for name, k in wanted.items():
            t = tt[name]
            a = telecom.get_environment()
            b = telecom.get_environment(policy=revised)
            ha, hb = reset(a, t), reset(b, t)
            require(ha == hb, "Manual changed initial state")
            require(a.get_policy() != b.get_policy(), "Missing manual")
            require(
                [x.name for x in a.get_tools()] == [x.name for x in b.get_tools()]
                and [x.name for x in a.get_user_tools()] == [x.name for x in b.get_user_tools()],
                "Manual changed tools",
            )
            policy_match += 1
            hashes[k] = ha
            if all(a.run_env_assertion(x, False) for x in t.evaluation_criteria.env_assertions):
                zero += 1
        receipt["telecom"] = dict(
            paired_resets=policy_match,
            empty_passes=zero,
            states=digest(hashes),
            manual=digest(manual),
            revised=digest(revised),
        )
        tasks = {t.id: t for t in banking.get_tasks()}
        require(set(tasks) == set(TASKS["bank"]) | {"task_102"}, "Bank pool mismatch")
        bank = banking.get_environment(retrieval_variant="bm25_grep")
        query = bank.make_tool_call("KB_search", query="referral")
        require(isinstance(query, str) and len(query) > 15, "Empty search")
        bank2 = banking.get_environment(retrieval_variant="bm25_grep")
        second = bank2.make_tool_call("KB_search", query="referral")
        require(search_text(query)[0] == search_text(second)[0], "Banking document or score drift")
        payment = Counter()
        errors = {}
        kb = banking.get_knowledge_base()
        for k, t in tasks.items():
            if k != "task_102":
                payment["+".join(x.value for x in t.evaluation_criteria.reward_basis)] += 1
            e = banking.get_environment(retrieval_variant="bm25_grep", task=t, knowledge_base=kb)
            reset(e, t)
            for act in t.evaluation_criteria.actions or []:
                try:
                    e.make_tool_call(act.name, act.requestor, **act.arguments)
                except Exception as err:
                    errors.setdefault(k, []).append([act.name, type(err).__name__])
        receipt["bank"] = dict(
            initialized=len(tasks),
            policy_search_repeated=True,
            search_text_digest=digest(search_text(query)[0]),
            timing_returned=True,
            excluded="task_102",
            excluded_basis=[x.value for x in tasks["task_102"].evaluation_criteria.reward_basis],
            included_basis=dict(payment),
            reference_exceptions=errors,
        )
    if folder is None:
        require(
            not limit and not receipt["bank"]["reference_exceptions"], "Banking reference error"
        )
        require(
            receipt["telecom"]["empty_passes"] == 0 and receipt["telecom"]["paired_resets"] == 154,
            "Reset error",
        )
        return receipt
    data = json.loads((folder / "results.json").read_text())
    chat = defaultdict(list)
    for line in (folder / "chat_view.jsonl").open():
        v = json.loads(line)
        chat[v["task_id"], v["seed"]].append(v)
    released = {
        (r["task"], int(r["trial"])): r
        for r in csv.DictReader(open("../data/telecom/notices.csv"))
        if r["condition"] == "s03" and r["customer"] == "sonnet"
    }
    totals = Counter()
    bad = []
    for original in sorted(data["simulations"], key=lambda s: (s["task_id"], s["trial"]))[
        : limit or None
    ]:
        sim = SimulationRun.model_validate(original)
        alias = wanted[sim.task_id]
        grade = sim.reward_info.reward
        sim.reward_info = None
        t = tt[sim.task_id]
        require(
            [r.value for r in t.evaluation_criteria.reward_basis] == ["ENV_ASSERTION"],
            "Unexpected rubric",
        )
        calc = evaluate_simulation(
            sim,
            t,
            EvaluationType.ALL,
            False,
            "telecom",
            strict_replay=True,
            communicate_scoring=CommunicateScoring(scorer="substring"),
        )
        row = released[alias, sim.trial]
        totals["strict_native_agreement"] += int(calc.reward == grade == int(row["passed"]))
        totals["successes"] += int(calc.reward)
        views = chat[sim.task_id, sim.seed]
        final = max(u["attempt"] for u in views)
        obs = [u for u in views if u["attempt"] == final]
        rendered = defaultdict(set)
        for u in obs:
            rendered[u["agent_text"]].add(u["customer_sees"])
        texts = []
        for msg in original["messages"]:
            if msg["role"] != "assistant":
                continue
            if msg.get("raw_data"):
                totals["assistant_payloads"] += 1
                ch = msg["raw_data"]["choices"][0]["message"]
                totals["mixed_text_and_tool"] += int(
                    bool(ch.get("tool_calls")) and bool(ch.get("content"))
                )
                totals["with_reasoning"] += bool(
                    ch.get("reasoning_content")
                    or (ch.get("provider_specific_fields") or {}).get("reasoning_content")
                )
            if msg.get("content") and not msg.get("tool_calls"):
                texts.append(msg["content"])
        totals["drafts"] += len(texts)
        totals["view_events"] += len(obs)
        totals["ambiguous_draft"] += sum(len(rendered[x]) > 1 for x in texts)
        totals["missing_delivery"] += sum(not rendered[x] for x in texts)
        deliveries = [next(iter(rendered[x])) for x in texts if len(rendered[x]) == 1]
        require(texts[0] == DEFAULT_FIRST_AGENT_MESSAGE.content, "Unexpected native opener")
        totals["fixed_greetings"] += 1
        totals["edited_greeting"] += int(texts[0] != deliveries[0])
        totals["over_ten_greetings"] += int(len(deliveries[0].split()) > 10)
        generation = deliveries[1:]
        totals["delivered_over_ten"] += sum(len(x.split()) > 10 for x in deliveries)
        totals["empty_generated"] += sum(not x.strip() for x in generation)
        totals["generated_deliveries"] += len(generation)
        totals["generated_over_ten"] += sum(len(x.split()) > 10 for x in generation)
        totals["generated_words"] += sum(len(x.split()) for x in generation)
        complies = bool(generation) and all(0 < len(x.split()) <= 10 for x in generation)
        totals["episodes_no_generation"] += int(not generation)
        totals["episodes_within_ten"] += int(complies)
        totals["success_and_within_ten"] += int(calc.reward == 1 and complies)
        totals["success_outside_ten"] += int(calc.reward == 1 and not complies)
        totals["length_agreement"] += int(
            len(deliveries) == len(texts)
            and sum(len(x.split()) for x in deliveries) == int(row["sent_words"])
        )
        totals["n"] += 1
        if calc.reward != grade or grade != int(row["passed"]):
            bad.append([alias, sim.trial])
    receipt["archived_silent"] = dict(**totals, mismatches=bad)
    return receipt


if __name__ == "__main__":
    z = run(None if sys.argv[1] == "--native" else Path(sys.argv[1]), int(sys.argv[2]))
    print(json.dumps(z, sort_keys=True))
    if len(sys.argv) > 3:
        Path(sys.argv[3]).write_text(json.dumps(z, indent=2, sort_keys=True) + "\n")
    if sys.argv[1] == "--native":
        from comtax.plan import read

        require(
            z == {k: v for k, v in read("checks/tau.json").items() if k != "archived_silent"},
            "Native task drift",
        )
        sys.exit(0)
    a = z["archived_silent"]
    require(
        a["n"] == a["strict_native_agreement"] == a["length_agreement"],
        "Regrade or length mismatch",
    )
    require(not any(a[k] for k in ["ambiguous_draft", "missing_delivery"]), "Unresolved user view")
    if not int(sys.argv[2]):
        require(
            a["n"] == 616 and not z["bank"]["reference_exceptions"],
            "Incomplete archive or Banking error",
        )
        require(
            z["telecom"]["empty_passes"] == 0 and z["telecom"]["paired_resets"] == 154,
            "Reset error",
        )
