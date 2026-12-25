"""Read-only view of private action evidence and its original event numbers."""

import json
from dataclasses import dataclass
from typing import Any

from comtax.ledger import digest
from comtax.observations import SCHEMA
from comtax.plan import require


@dataclass
class Action:
    pos: int
    end: int
    actor: str
    name: str
    args: dict
    result: Any
    offered: frozenset
    other: frozenset
    error: bool | None = None
    state: dict | None = None

    @property
    def accepted(self):
        return self.error is False and self.name in self.offered


def indexes(events):
    return sorted({v.pos if isinstance(v, Action) else v for v in events})


def score(value, events, **details):
    return dict(value=value, evidence=indexes(events), details=details)


def count(events):
    return score(len(events), events)


class Trace:
    """Join an action to its result by actor and ID, never by name alone."""

    def __init__(self, log, events):
        self.log = log
        self.events = events
        self.row = events[0]["payload"]["meta"]["assignment"]
        self.artifacts = {e["payload"]["sha256"] for e in events if e["kind"] == "artifact"}
        self.actions = self._actions()
        self.reference = self.read("task_reference")
        self.delivered = self.indices("delivery")

    def indices(self, kind):
        return [e["seq"] for e in self.events if e["kind"] == kind]

    def payloads(self, kind):
        return [(e["seq"], e["payload"]) for e in self.events if e["kind"] == kind]

    def read(self, label):
        hits = [x["sha256"] for _, x in self.payloads("artifact") if x["label"] == label]
        require(len(hits) <= 1, "Duplicate reference")
        return json.loads(self.log.fetch(hits[0])) if hits else None

    def _actions(self):
        schema = dict(solver=frozenset(), user=frozenset())
        actions = []
        pending = {}
        states = 0
        for e in self.events:
            k, p, pos = e["kind"], e["payload"], e["seq"]
            if k == "request" and p["role"] in ("solver", "simulator"):
                who = "solver" if p["role"] == "solver" else "user"
                schema[who] = frozenset(x["name"] for x in p["tools"])
            elif k == "tool_call":
                who = p["actor"]
                key = who, p["tool_id"]
                require(key not in pending, "Ambiguous action")
                other = "solver" if who == "user" else "user"
                action = Action(
                    pos, -1, who, p["name"], p["dispatched"], None, schema[who], schema[other]
                )
                pending[key] = action
                actions.append(action)
            elif k == "native" and "tool_id" in p:
                [action] = [a for (_, cid), a in pending.items() if cid == p["tool_id"]]
                action.error = bool(p["error"])
            elif k == "state" and p.get("schema") == SCHEMA:
                [action] = pending.values()
                states += 1
                require(
                    (action.actor, action.name, states) == (p["actor"], p["name"], p["index"])
                    and p["returned"]
                    and action.state is None,
                    "Wrong observation",
                )
                require(
                    p["before"].keys() == p["after"].keys()
                    and all(
                        h in self.artifacts
                        for side in ("before", "after")
                        for h in p[side].values()
                    ),
                    "Missing state artifact",
                )
                require(
                    p["changed"] == sorted(k for k, v in p["before"].items() if v != p["after"][k]),
                    "State change does not match observations",
                )
                action.state = p
            elif k == "tool_result":
                action = pending.pop((p["actor"], p["tool_id"]))
                require(action.name == p["name"], "Result label changed")
                action.end, action.result = pos, p["result"]
        require(not pending, "Unfinished tool")
        require(states in (0, len(actions)), "Partial state sequence")
        return actions

    def has_states(self):
        return any(p.get("schema") == SCHEMA for _, p in self.payloads("snapshot")) and all(
            a.state for a in self.actions
        )

    def verify_states(self):
        if self.row["setting"] not in ("published", "revised", "bank", "car"):
            return
        require(self.has_states(), "No state recording for this run")
        [initial] = [p for _, p in self.payloads("snapshot") if p.get("schema") == SCHEMA]
        components = [initial["components"]]
        components.extend(a.state[s] for a in self.actions for s in ("before", "after"))
        for key in {key for group in components for key in group.values()}:
            require(
                key in self.artifacts and digest(json.loads(self.log.fetch(key))) == key,
                "Unrecoverable environment state",
            )
