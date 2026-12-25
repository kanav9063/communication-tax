"""Cross-attempt invariants. A structurally valid individual trace can still be incomparable."""

from collections import Counter, defaultdict

from .ledger import digest
from .plan import require


class BatchChecks:
    """Compare fixed task inputs and service versions, never trial outcomes or user replies."""

    environment = (
        "adapter",
        "benchmark_rev",
        "image_digest",
        "evaluator",
        "loaded",
        "native_domain",
        "native_policy",
        "native_task",
        "user_system",
        "customer_seed",
        "customer_system",
        "driver_prompt",
        "initial",
        "task_hash_native",
        "step_limit",
        "limits_effective",
        "scoring",
        "tool_schema",
    )
    program = ("runtime_hash", "git_sha", "run_config")

    def __init__(self):
        self.checks = defaultdict(dict)
        self.tasks = Counter()
        self.versions = Counter()
        self.reasoning = Counter()
        self.calls = Counter()
        self.present = Counter()
        self.inspected = 0

    def see(self, group, field, value, aid):
        key = digest(value)
        observed = self.checks[group, field].setdefault(key, {"example": aid, "observations": 0})
        observed["observations"] += 1

    def observe(self, aid, events):
        start = events[0]["payload"]
        meta = start["meta"]
        row = meta["assignment"]
        require(events[-1]["kind"] == "finish", "Only audit completed episodes for drift")
        self.inspected += 1
        for field in self.program:
            self.see("runtime", field, meta.get(field), aid)
        if row["method"] == "solver":
            task = row["setting"] + "/" + row["task"]
            self.tasks[task] += 1
            for field in self.environment + ("native_system",):
                self.see(task, field, meta.get(field), aid)
            initial = set()
            for event in events:
                obj = event["payload"]
                if event["kind"] != "request" or obj["role"] in initial:
                    continue
                role = obj["role"]
                initial.add(role)
                if role in ("solver", "simulator"):
                    # The solver's system message includes the intervention. Its unmodified
                    # form is checked above, before applying the instruction and reminder.
                    self.see(task, role + "_initial_tools", obj.get("tools", []), aid)
                    if role == "simulator":
                        self.see(task, "simulator_system", obj["messages"][0], aid)
        for event in events:
            if event["kind"] != "response":
                continue
            obj = event["payload"]
            model = obj["model"]
            role = obj["role"]
            endpoint = role + "/" + model
            self.calls[endpoint] += 1
            version = obj.get("version")
            if isinstance(version, str) and version.strip():
                self.see(model, "provider_version", version, aid)
                self.versions[endpoint + "/" + digest(version)] += 1
            else:
                self.versions[endpoint + "/unknown"] += 1
            if role == "solver":
                reason = obj.get("reasoning") or {}
                state = reason.get("status", "missing")
                self.reasoning[model + "/" + state] += 1
                if reason.get("blocks"):
                    self.present[model] += 1

    def report(self):
        conflicts = []
        for (group, field), variants in sorted(self.checks.items()):
            if len(variants) > 1:
                conflicts.append(dict(group=group, field=field, values=variants))
        return dict(
            completed=self.inspected,
            task_groups=len(self.tasks),
            repeated_task_groups=sum(n > 1 for n in self.tasks.values()),
            versions=dict(self.versions),
            calls=dict(self.calls),
            reasoning=dict(self.reasoning),
            responses_with_blocks=dict(self.present),
            missing_versions=sum(n for k, n in self.versions.items() if k.endswith("/unknown")),
            differences=conflicts,
            consistent=not conflicts,
        )
