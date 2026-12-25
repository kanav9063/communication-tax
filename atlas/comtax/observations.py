"""Private state measurements. These do not enter a prompt or call any extra tools.

Save a copy only when a component changes. Record both sides of every invocation,
including rejected calls. Keep the evidence to re-evaluate a change years later.
"""

from contextlib import contextmanager

from .ledger import digest, wire
from .plan import require

SCHEMA = "comtax.observation/1"


def save_json(session, label, value):
    return session.log.artifact(session.aid, label, wire(value).decode(), "application/json")


def tau_components(env):
    """Read existing databases, without invoking the action or reward functions."""
    out = {}
    for role, api in (("account", env.tools), ("customer", env.user_tools)):
        db = getattr(api, "db", None)
        if db is not None:
            out[role] = db.model_dump(mode="json")
    require("account" in out, "Missing native account database")
    return out


class States:
    def __init__(self, session, snapshot):
        self.session = session
        self.snapshot = snapshot
        self.saved = set()
        self.steps = 0

    def capture(self):
        ids = {}
        for name, value in self.snapshot().items():
            key = digest(value)
            if key not in self.saved:
                saved = save_json(self.session, "state_" + name, value)
                require(saved == key, "State was not archived exactly")
                self.saved.add(key)
            ids[name] = key
        return ids

    def start(self):
        # Some benchmarks initialize the database just before the first turn.
        self.session.emit("snapshot", schema=SCHEMA, components=self.capture())

    @contextmanager
    def tool(self, actor, name):
        before = self.capture()
        self.steps += 1
        ok = False
        try:
            yield
            ok = True
        finally:
            after = self.capture()
            require(before.keys() == after.keys(), "State schema changed")
            self.session.emit(
                "state",
                schema=SCHEMA,
                index=self.steps,
                actor=actor,
                name=name,
                before=before,
                after=after,
                returned=ok,
                changed=sorted(k for k in before if before[k] != after[k]),
            )
