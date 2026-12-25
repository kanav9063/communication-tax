"""Pin what the worker actually loads in addition to the source file hashes."""

from functools import lru_cache

from .ledger import digest
from .plan import TASKS, read, require


@lru_cache(maxsize=1)
def bindings():
    result = read("bindings.json")
    require(set(result) == set(TASKS), "Bindings missing a setting")
    for key, rows in result.items():
        require(set(rows) == set(TASKS[key]), "Bindings missing a task")
    return result


def expected(row):
    return bindings()[row["setting"]][row["task"]]


def pin(row, identity):
    result = digest(identity)
    require(result == expected(row), "The loaded problem differs from the frozen task")
    return result


def tau_identity(o, task):
    from tau2.orchestrator.orchestrator import DEFAULT_FIRST_AGENT_MESSAGE

    opener = task.agent_opener or (o.initial_agent_message or DEFAULT_FIRST_AGENT_MESSAGE).content
    return dict(
        task=digest(task.model_dump(mode="json")),
        domain=o.domain,
        system=digest(o.agent.system_prompt),
        policy=digest(o.environment.get_policy()),
        greeting=digest(opener),
    )


def car_identity(car, scenario):
    return dict(
        task=digest(car.task.model_dump(mode="json")),
        wiki=digest(car.wiki),
        tools=digest([t["function"] for t in car.tools_info]),
        initial=car.state_hashes[0],
        scenario=digest(scenario),
    )


def repo_identity(view):
    opening, driver, source = view
    return dict(opening=digest(opening), driver=digest(driver), source=source)
