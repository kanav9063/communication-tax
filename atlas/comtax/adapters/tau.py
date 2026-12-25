"""Bridge for the pinned τ² text orchestrator. Run one attempt per isolated process.
The upstream orchestrator still executes tools, enforces ordering and performs scoring.
The two generate callbacks only select the transcript shown to the respective caller.
"""

import json
from contextlib import ExitStack
from functools import lru_cache
from unittest.mock import patch

from .. import customer
from ..identity import pin, tau_identity
from ..ledger import digest
from ..observations import States, save_json, tau_components
from ..plan import MODELS, ROOT, STUDY, require
from ..routing import Session, simulator_view


@lru_cache(maxsize=2)
def tasks(bank):
    from tau2.domains.banking_knowledge import environment as banking
    from tau2.domains.telecom import environment as tel

    native = banking.get_tasks() if bank else tel.get_tasks(None)
    return {t.id: t for t in native}


def bind(row):
    from tau2.data_model.semantic_communication import CommunicateScoring
    from tau2.data_model.simulation import TextRunConfig
    from tau2.runner.build import _build_env_kwargs, build_orchestrator

    require(row["setting"] in ("published", "revised", "bank"), "Wrong adapter")
    bank = row["setting"] == "bank"
    keys = json.loads((ROOT.parent / "experiments/telecom/tasks.json").read_text())
    task = tasks(bank)[row["task"] if bank else keys[row["task"]]].model_copy(deep=True)
    cfg = TextRunConfig(
        domain="banking_knowledge" if bank else "telecom",
        agent="llm_agent",
        llm_agent="openai/" + MODELS[row["model"]]["endpoint"],
        llm_user="openai/" + STUDY["simulator"]["endpoint"],
        seed=customer.PERSONA_SEED,
        max_steps=100,
        max_errors=10,
        retrieval_config="bm25_grep" if bank else None,
        communicate_scoring=CommunicateScoring(scorer="substring"),
    )
    o = build_orchestrator(cfg, task, seed=customer.trial_seed(row))
    kwargs = _build_env_kwargs(cfg, task, language_context=o.call_context.language)
    if row["setting"] == "revised":
        policy = o.agent.domain_policy
        for old, new in json.loads(
            (ROOT.parent / "experiments/telecom/manual_edits.json").read_text()
        ):
            require(policy.count(old) == 1, "Manual changed")
            policy = policy.replace(old, new)
        o.agent.domain_policy = policy
        o.environment.policy = policy
        require(o.environment.get_policy() == policy, "Environment policy mismatch")
    require(
        task.evaluation_criteria
        and {x.value for x in task.evaluation_criteria.reward_basis}
        <= ({"DB", "ACTION"} if bank else {"ENV_ASSERTION"}),
        "Unexpected evaluator",
    )
    return o, task, kwargs


def _shape(message):
    content = message.content
    if message.role == "tool":
        return dict(role="tool", content=content, tool_call_id=message.id)
    calls = getattr(message, "tool_calls", None)
    if calls:
        return dict(
            role=message.role,
            content=content or None,
            tool_calls=[dict(name=c.name, arguments=c.arguments, id=c.id) for c in calls],
        )
    return dict(role=message.role, content=content)


def run(log, row, transport, metadata, *, lane="fixture", attempt=1):
    import tau2.agent.llm_agent as agent
    import tau2.user.user_simulator as user
    from tau2.data_model.message import AssistantMessage, ToolCall
    from tau2.orchestrator.orchestrator import DEFAULT_FIRST_AGENT_MESSAGE
    from tau2.runner.simulation import run_simulation

    try:
        orchestrator, task, kwargs = bind(row)
        frozen = pin(row, tau_identity(orchestrator, task))
        user_binding = customer.record(row)
        customer.check(row, user_binding, orchestrator.user.system_prompt)
    except Exception as exc:
        # Include failed setup in the denominator even when an environment cannot be built.
        with Session(log, row, transport, "", metadata, lane=lane, attempt=attempt) as s:
            s.fail("setup", type(exc).__name__, message=str(exc))
        raise
    system = orchestrator.agent.system_prompt
    meta = dict(
        metadata,
        **user_binding,
        loaded=frozen,
        adapter="tau/1",
        native_task=digest(task.model_dump(mode="json")),
        native_domain=orchestrator.domain,
        native_policy=digest(orchestrator.environment.get_policy()),
        limits_effective={"steps": 100, "errors": 10},
    )
    with Session(log, row, transport, system, meta, lane=lane, attempt=attempt) as s:
        first = (
            task.agent_opener
            or (orchestrator.initial_agent_message or DEFAULT_FIRST_AGENT_MESSAGE).content
        )
        s.greeting(first)
        save_json(s, "task_reference", task.model_dump(mode="json"))
        states = States(s, lambda: tau_components(orchestrator.environment))
        initial = True
        original = orchestrator._execute_tool_calls
        pending = []

        def generate(role, **kw):
            nonlocal initial
            if initial:
                states.start()
                initial = False
            history = [_shape(m) for m in kw["messages"]]
            require(history[0]["role"] == "system", "Missing native system prompt")
            schemas = [t.openai_schema["function"] for t in kw.get("tools") or []]
            if role == "solver":
                require(
                    history[0]["content"] == system and history[1:] == s.solver,
                    "Native solver history diverged",
                )
                reply = s.solve(schemas)
                if not reply.tools:
                    s.deliver("send/" + str(s.call_count), reply.text)
            else:
                # τ² supplies original drafts in the flipped transcript. Swap *only* those messages.
                customer.check(row, user_binding, history[0]["content"])
                machine = simulator_view(history[0]["content"], s.recipient)
                require(len(history) == len(machine), "Missing native user turn")
                sent = [v[1] for v in s.deliveries.values()]
                j = 0
                for i, (before, after) in enumerate(zip(history, machine)):
                    if i > 1 and after["role"] == "user":
                        require(
                            before["role"] == "user" and before["content"] == sent[j],
                            "Unexpected inbound draft",
                        )
                        j += 1
                    else:
                        require(before == after, "Native user history diverged")
                require(j == len(sent), "Skipped delivery")
                reply = s.simulate(history[0]["content"], schemas)
                if not reply.tools:
                    s.user(reply.text)
            if reply.tools:
                pending.append((role, reply))
            return AssistantMessage(
                role="assistant",
                content=reply.text or None,
                cost=0.0,
                tool_calls=[ToolCall(**c, requestor="assistant") for c in reply.tools] or None,
            )

        def execute(native):
            role, reply = pending.pop(0)
            require(
                [c.id for c in native] == [c["id"] for c in reply.tools], "Native tool IDs changed"
            )
            results = []

            def forward(name, args):
                c = native[len(results)]
                require(
                    name == c.name
                    and args == c.arguments
                    and c.requestor == ("assistant" if role == "solver" else "user"),
                    "Native tool mismatch",
                )
                with states.tool("solver" if role == "solver" else "user", name):
                    result = original([c])[0]
                results.append(result)
                s.emit(
                    "native",
                    tool_id=c.id,
                    error=result.error,
                    execution_status=result.execution_status,
                )
                return result.content

            s.act(reply, forward, actor="solver" if role == "solver" else "user")
            return results

        # Scoped callbacks. Never share this process between concurrent attempts.
        with ExitStack() as stack:
            stack.enter_context(
                patch.object(agent, "generate", lambda **k: generate("solver", **k))
            )
            stack.enter_context(patch.object(user, "generate", lambda **k: generate("user", **k)))
            stack.enter_context(patch.object(orchestrator, "_execute_tool_calls", execute))
            result = run_simulation(orchestrator, env_kwargs=kwargs or None)
        require(not pending, "Unobserved tool dispatch")
        require(result.reward_info is not None, "No grade")
        data = result.model_dump(mode="json")
        s.log.artifact(
            s.aid, "native_simulation", json.dumps(data, ensure_ascii=False), "application/json"
        )
        s.grade(
            result.reward_info.reward,
            native="tau2",
            details=data["reward_info"],
            reason=result.termination_reason.value,
        )
        return s.aid
