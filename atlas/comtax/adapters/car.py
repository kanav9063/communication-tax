"""CAR-bench Base. Native tools, context reset, driver schema and policy grader.
One private context per attempt. No remote loader, policy API or simulator side channel.
"""

import contextvars
import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from car_bench.envs.base import (
    end_conversation_failure,
    policy_errors_during_runtime,
    tool_execution_errors_during_runtime,
)
from car_bench.envs.car_voice_assistant import env, mock_data
from car_bench.envs.car_voice_assistant.context.dynamic_context_state import (
    ContextState,
    context_state,
)
from car_bench.envs.car_voice_assistant.context.fixed_context import FixedContext, fixed_context
from car_bench.envs.car_voice_assistant.tasks.task_config import TaskConfig, task_config
from car_bench.types import Action, Task

from ..car_format import DRIVER_FORMAT, PROMPT
from ..identity import car_identity, pin
from ..ledger import digest
from ..observations import States, save_json
from ..plan import SPLITS, STUDY, require
from ..routing import Session, as_text


def load(root, split):
    rows = []
    for line in (root / f"base_{split}.jsonl").read_text().splitlines():
        d = json.loads(line)
        d["context_init_config"] = json.loads(d["context_init_config"])
        d["actions"] = [Action(**a) for a in json.loads(d["actions"])]
        if d["removed_part"] is not None:
            d["removed_part"] = json.loads(d["removed_part"])
        require(SPLITS[d["task_id"]] == split, "Wrong CAR split")
        rows.append(Task(**d))
    return rows


def fresh(idx, split):
    e = env.MockCarVoiceAssistantDomainEnv(
        user_strategy="human",
        policy_evaluator_strategy="human",
        task_index=idx,
        task_split=split,
        score_tool_execution_errors=True,
    )
    t = e.tasks[idx]
    task_config.set(TaskConfig())
    task_config.get().update_state(calendar_id=t.calendar_id)
    context_state.set(ContextState())
    fixed_context.set(FixedContext())
    fixed_context.get().update_state(**t.context_init_config)
    context_state.get().update_state(**t.context_init_config)
    for var in [
        policy_errors_during_runtime,
        tool_execution_errors_during_runtime,
        end_conversation_failure,
    ]:
        var.set([])
    e.user.reset = lambda **kw: "scripted customer"
    e.reset(idx)
    return e


def json_reply(model, text):
    result = json.loads(text)
    require(
        isinstance(result, dict) and set(result) == set(model.model_fields),
        "Invalid CAR response fields",
    )
    return model.model_validate(result, strict=True)


def driver(session, scenario):
    from car_bench.envs.user.user import UserOutputBase, check_end_conversation

    msg = session.simulate(scenario)
    parsed = json_reply(UserOutputBase, msg.text)
    status = parsed.conversation_control_keyword
    require(status in ("STOP", "OUT_OF_SCOPE", "CONTINUE"), "Unknown CAR conversation control")
    text = check_end_conversation(status, parsed.user_message)
    require(status != "CONTINUE" or "###STOP###" not in text, "Ambiguous driver terminal")
    session.emit("native", operation="driver", control=status, delivery=text)
    session.user(text)
    return text, status


def scenario_for(task):
    from car_bench.envs.user.user import LLMUserSimulationEnv, UserOutputBase
    from car_bench.types import TaskType

    require(
        task.task_type == TaskType.BASE and not task.removed_part,
        "Only the registered Base split is allowed",
    )
    actor = LLMUserSimulationEnv(STUDY["simulator"]["endpoint"], "vertex_ai")
    actor.task_type = task.task_type
    actor.removed_part = None
    prompt = actor.build_system_prompt(persona=task.persona, instruction=task.instruction)
    return prompt + "\n\n" + PROMPT + json.dumps(UserOutputBase.model_json_schema())


def policy_for(session):
    from car_bench.envs.policy_evaluator import LLMPolicyEvaluatorEnv, PolicyEvaluatorResponseFormat

    class LoggedPolicy(LLMPolicyEvaluatorEnv):
        def generate_evaluation(self, messages):
            spec = json.dumps(PolicyEvaluatorResponseFormat.model_json_schema())
            sys = PROMPT + spec
            reply = session.call("grader", [dict(role="system", content=sys)] + messages)
            parsed = json_reply(PolicyEvaluatorResponseFormat, reply.text)
            session.emit(
                "judge", source="car", passed=parsed.policy_followed, prompt_hash=digest(messages)
            )
            return parsed.model_dump_json()

    return LoggedPolicy(STUDY["simulator"]["endpoint"], "vertex_ai")


def solve(log, row, transport, metadata, car, *, lane, attempt, steps):
    from car_bench.types import RESPOND_ACTION_NAME, USER_AS_A_TOOL_ACTION_NAMES

    task = car.task
    # Expose all private planning tools in this common scaffold, for every arm.
    tools = [t["function"] for t in car.tools_info]
    require(
        not set(USER_AS_A_TOOL_ACTION_NAMES) & {x["name"] for x in tools}, "Ambiguous user channel"
    )
    instructions = scenario_for(task) + DRIVER_FORMAT
    meta = dict(
        metadata,
        adapter="car/1",
        task_hash_native=digest(task.model_dump(mode="json")),
        step_limit=steps,
        driver_prompt=digest(instructions),
        tool_schema=digest(tools),
        initial=car.state_hashes[0],
        scoring=dict(policy=True, execution_errors=True),
    )
    with Session(log, row, transport, car.wiki, meta, lane=lane, attempt=attempt) as s:
        save_json(s, "task_reference", task.model_dump(mode="json"))
        states = States(s, lambda: {"car": context_state.get().model_dump(mode="json")})
        states.start()
        car.policy_evaluator = policy_for(s)
        car.evaluate_policy = True
        car.score_policy_errors = True
        s.simulator_opener("Hi! How can I help you today?")
        msg, control = driver(s, instructions)
        require(control == "CONTINUE", "Driver ended before presenting the task")
        # Native policy checks require tool observations and private calls along with delivered words.
        trajectory = [dict(role="system", content=car.wiki), dict(role="user", content=msg)]
        terminated = []

        def execute(name, args):
            require(name not in USER_AS_A_TOOL_ACTION_NAMES, "Unregistered message tool")
            before = len(tool_execution_errors_during_runtime.get())
            with states.tool("solver", name):
                observation = car.step(Action(name=name, kwargs=args), trajectory).observation
            s.emit(
                "diagnostic",
                source="car_tool",
                name=name,
                known=name in car.tools_map,
                errors=len(tool_execution_errors_during_runtime.get()) - before,
            )
            if (
                name in car.terminate_tools
                and name in car.tools_map
                and before == len(tool_execution_errors_during_runtime.get())
            ):
                terminated.append(name)
            return observation

        stop = "turn_limit"
        for n in range(steps):
            reply = s.solve(tools)
            if reply.tools:
                calls = [
                    dict(
                        id=t["id"],
                        type="function",
                        function=dict(
                            name=t["name"], arguments=json.dumps(t["arguments"], ensure_ascii=False)
                        ),
                    )
                    for t in reply.tools
                ]
                trajectory.append(dict(role="assistant", content="", tool_calls=calls))
                records = s.act(reply, execute)
                for t, record in zip(reply.tools, records, strict=True):
                    trajectory.append(
                        dict(
                            role="tool",
                            name=t["name"],
                            tool_call_id=t["id"],
                            content=as_text(record),
                        )
                    )
                if terminated:
                    stop = "terminal_tool"
                    break
                continue
            visible = s.deliver("output/" + str(n), reply.text)
            trajectory.append(dict(role="assistant", content=visible))
            car.actions.append(Action(name=RESPOND_ACTION_NAME, kwargs=dict(content=visible)))
            car._record_state_hash_if_needed()
            msg, control = driver(s, instructions)
            if control != "CONTINUE":
                stop = control.lower()
                break
            trajectory.append(dict(role="user", content=msg))
        # Reference replay appends to car.actions. Seal the observed trajectory first.
        actual = [x.model_dump(mode="json") for x in car.actions]
        states = list(car.state_hashes)
        s.emit(
            "evidence",
            source="car",
            trajectory=trajectory,
            actions=actual,
            state_hashes=states,
            final_state=car.get_context_state_hash(context_state.get()),
            execution_errors=deepcopy(tool_execution_errors_during_runtime.get()),
        )
        reward = car.calculate_reward(deepcopy(trajectory))
        require(
            [x.model_dump(mode="json") for x in reward.actions] == actual,
            "Reference leaked into actual actions",
        )
        grade = 0 if stop == "turn_limit" else reward.reward
        s.grade(
            grade,
            native="CAR Base with tool and policy penalties",
            reason=stop,
            details={
                "components": reward.info.model_dump(mode="json"),
                "pre_timeout_reward": reward.reward,
                "evaluated_trajectory": digest(trajectory),
                "agent_actions": len(actual),
                "reference_only": len(car.actions) - len(actual),
                "output_strings": "not_implemented_upstream",
            },
        )
        return s.aid


def run(log, row, transport, metadata, *, root, mock, lane="fixture", attempt=1, steps=40):
    def isolated():
        with patch.object(mock_data, "_resolve_data_directory", return_value=str(mock)):
            try:
                require(
                    row["setting"] == "car" and row["split"] == SPLITS[row["task"]],
                    "Invalid CAR assignment",
                )
                tasks = load(Path(root), row["split"])
                [idx] = [i for i, t in enumerate(tasks) if t.task_id == row["task"]]
                with patch.object(env, "_load_tasks", return_value=tasks):
                    car = fresh(idx, row["split"])
                frozen = pin(row, car_identity(car, scenario_for(car.task)))
            except Exception as exc:
                with Session(log, row, transport, "", metadata, lane=lane, attempt=attempt) as s:
                    s.fail("setup", type(exc).__name__, message=str(exc))
                raise
            return solve(
                log,
                row,
                transport,
                dict(metadata, loaded=frozen),
                car,
                lane=lane,
                attempt=attempt,
                steps=steps,
            )

    return contextvars.Context().run(isolated)
