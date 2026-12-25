"""Offline operator commands for the private evidence store. No provider calls."""

import argparse
import json
from collections import Counter
from pathlib import Path

from .analysis import attach_metrics
from .audit import inspect
from .custody import finance, inventory, snapshot, verify_copy
from .ledger import Ledger, digest
from .plan import STUDY, TASKS, by_id, cells, episode, require
from .review import cast, write_queue
from .routing import plan_hash
from .site import private_write


def visible_turns(log, aid, *, actions=False, reasoning=False, complete=False):
    """Local-only projection. Never forward these records to a website or an external model."""
    tx = log.trace(aid)
    events = []
    for event in tx:
        k, p = event["kind"], event["payload"]
        basic = {"seq": event["seq"], "event": k, "utc": event["time"]}
        if complete:
            view = p
            if k == "artifact":
                view = dict(p, artifact=log.fetch(p["sha256"]))
        elif k in ("user", "delivery", "draft", "opener", "driver_opener"):
            view = p
        elif k in ("tool_call", "tool_result"):
            if not actions and p["name"] != "ask_human":
                continue
            view = p
        elif k == "response":
            view = {
                key: p.get(key)
                for key in ("role", "model", "version", "usage", "stop", "latency_ms")
            }
            view["reasoning"] = (
                p["reasoning"] if reasoning else {"status": p["reasoning"]["status"]}
            )
        elif k in ("finish", "aborted"):
            view = p
        elif k == "failure":
            view = {k: v for k, v in p.items() if k != "record"}
        elif k == "grade":
            view = {"native": p["native"], "score": p["score"]}
        else:
            continue
        events.append(dict(**basic, data=view))
    return {
        "attempt": aid,
        "hash": tx[-1]["hash"],
        "events": events,
        "scores": log.scores(aid),
        "audit": inspect(log, aid),
    }


def roster(*, model, setting=None, wave=None, repeat=None):
    """A literal all selects the entire registered set, still subject to the other filters."""
    require(isinstance(model, str) and model, "Select a registered solver or all")
    require(
        repeat is None or type(repeat) is int and 1 <= repeat <= STUDY["repeats"], "Unknown repeat"
    )
    plans = []
    for c in cells():
        if (
            model not in ("all", c["model"])
            or setting
            and c["setting"] != setting
            or wave
            and c["wave"] != wave
        ):
            continue
        for t in TASKS[c["setting"]]:
            for r in [repeat] if repeat else range(1, 1 + STUDY["repeats"]):
                plans.append(episode(c["setting"], c["model"], c["arm"], t, r)["run"])
    require(plans, "Empty cohort")
    return dict(
        plan=plan_hash(), model=model, setting=setting, wave=wave, repeat=repeat, runs=plans
    )


def checked_roster(path):
    d = json.loads(Path(path).read_bytes())
    require(
        d == roster(**{k: d[k] for k in ("model", "setting", "wave", "repeat")}),
        "Incomplete or stale roster",
    )
    return d


class Cohort:
    """Read a frozen cross-worker batch. Ledger attribution is by run, never by success."""

    def __init__(self, logs, selector, lane):
        self.items = []
        self.logs = {}
        self.owners = {}
        self.outside = 0
        self.plan = selector
        for log in logs:
            log.quick_check()
            for aid, mode, run, n in log.attempts():
                if mode != lane:
                    continue
                row = by_id(run)
                if any(
                    selector[k] and (k != "model" or selector[k] != "all") and selector[k] != row[k]
                    for k in ("model", "setting", "repeat", "wave")
                ):
                    self.outside += 1
                    continue
                require(
                    aid not in self.logs and self.owners.setdefault(run, log) is log,
                    "Cross-worker duplicate or split retry chain",
                )
                self.items.append((aid, mode, run, n))
                self.logs[aid] = log

    def attempts(self):
        return sorted(self.items)

    def trace(self, aid):
        if aid in self.logs:
            return self.logs[aid].trace(aid)
        # P2 final-message controls may refer to an earlier P0 baseline in the same ledger.
        lane, run, n = aid.split(":")
        hits = {
            log
            for log in set(self.logs.values())
            if log.db.execute(
                "SELECT 1 FROM attempts WHERE aid=? AND lane=? AND run=? AND attempt=?",
                (aid, lane, run, int(n)),
            ).fetchone()
        }
        require(len(hits) == 1, "Cannot identify unique parent")
        return hits.pop().trace(aid)

    def fetch(self, h):
        for log in set(self.logs.values()):
            if log.db.execute("SELECT 1 FROM artifacts WHERE hash=?", (h,)).fetchone():
                return log.fetch(h)
        raise ValueError("Missing artifact")

    def scores(self, aid):
        return self.logs[aid].scores(aid)


def complete_batch(paths, manifest, out, lane):
    from contextlib import ExitStack

    frozen = checked_roster(manifest)
    with ExitStack() as stack:
        logs = [stack.enter_context(Ledger(p, read_only=True)) for p in paths]
        for log in logs:
            log.db.execute("BEGIN")
        group = Cohort(logs, frozen, lane)
        for aid, _, run, _ in group.attempts():
            parent = by_id(run)["parent"]
            if parent:
                child = group.logs[aid]
                start = child.trace(aid)[0]["payload"]["meta"]
                require(
                    start.get("parent_aid")
                    and child.trace(start["parent_aid"])[0]["payload"]["run"] == parent,
                    "Derived edit linked to another file or wrong parent",
                )
                require(
                    inspect(child, start["parent_aid"])["status"] == "complete",
                    "Baseline failed its own audit",
                )
        report = write_queue(group, frozen["runs"], out, lane)
        missing = sorted(set(frozen["runs"]) - set(x[2] for x in group.attempts()))
        private_write(Path(out) / "missing.json", missing)
        heads = []
        for aid, *_ in group.attempts():
            if aid in report["quarantined"]:
                heads.append([aid, None])
                continue
            db = group.logs[aid].db
            head = db.execute(
                "SELECT hash FROM events WHERE aid=? ORDER BY seq DESC LIMIT 1", (aid,)
            ).fetchone()[0]
            heads.append([aid, head, sorted(s["id"] for s in group.scores(aid))])
        proof = dict(
            plan=plan_hash(),
            lane=lane,
            roster=digest(frozen),
            heads=digest(heads),
            report=digest(report),
            reviewed=report["reviewed"],
            required=len(report["queue"]),
            missing=len(missing),
            excluded_other_cohorts=group.outside,
            review_complete=report["review_complete"],
        )
        private_write(Path(out) / "cohort.json", proof)
        from .batch_receipt import build

        review = build(frozen, lane, report, heads)
        if review:
            private_write(Path(out) / "summary.json", review)
        return proof


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(required=True, dest="op")
    for key in [
        "list",
        "inventory",
        "cost",
        "snapshot",
        "restore",
        "view",
        "score",
        "extra",
        "traits",
        "activity",
        "length",
        "retire",
        "queue",
        "roster",
    ]:
        s = sub.add_parser(key)
        if key not in ("restore", "queue", "roster"):
            s.add_argument("journal", type=Path)
        if key in ("view", "score", "extra", "retire"):
            s.add_argument("attempt")
        if key in ("list", "cost", "queue", "traits", "activity", "length"):
            s.add_argument("--lane", choices=("fixture", "pilot", "study"), required=True)
        if key in ("snapshot", "roster", "queue", "view"):
            s.add_argument("out", type=Path)
        if key == "list":
            s.add_argument("--match", default="")
        if key == "roster":
            s.add_argument(
                "--model",
                required=True,
                help="Solver ID or all to check drift across solver batches",
            )
            s.add_argument("--setting")
            s.add_argument("--wave")
            s.add_argument("--repeat", type=int, choices=[1, 2])
        if key == "restore":
            s.add_argument("directory", type=Path)
        if key == "queue":
            s.add_argument("--roster", type=Path, required=True)
            s.add_argument("journals", nargs="+", type=Path)
        if key == "view":
            s.add_argument("--actions", action="store_true")
            s.add_argument("--provider-reasoning", action="store_true")
            s.add_argument(
                "--all-private",
                action="store_true",
                help="Include all journal payloads and artifacts locally",
            )
        if key in ("score", "extra"):
            s.add_argument("annotation", type=Path)
        if key == "retire":
            s.add_argument("--head", required=True)
            s.add_argument("--reason", required=True)
            s.add_argument("--reviewer", required=True)
    a = p.parse_args()
    if a.op == "roster":
        result = roster(model=a.model, setting=a.setting, wave=a.wave, repeat=a.repeat)
        private_write(a.out, result)
        return {"rows": len(result["runs"]), "hash": digest(result)}
    if a.op == "queue":
        return complete_batch(a.journals, a.roster, a.out, a.lane)
    if a.op == "restore":
        return verify_copy(a.directory)
    require(a.journal.is_file(), "Journal does not exist")
    with Ledger(
        a.journal,
        read_only=a.op not in ("score", "extra", "traits", "activity", "length", "retire"),
    ) as log:
        if a.op == "snapshot":
            return snapshot(log, a.out)
        if a.op == "inventory":
            return inventory(log)
        if a.op == "cost":
            return finance(log, a.lane)
        if a.op == "list":
            return [
                dict(
                    attempt=aid,
                    **dict(
                        zip(
                            ("last", "event", "head"),
                            log.db.execute(
                                "SELECT seq,kind,hash FROM events WHERE aid=? ORDER BY seq DESC LIMIT 1",
                                (aid,),
                            ).fetchone(),
                        )
                    ),
                )
                for aid, lane, run, n in log.attempts()
                if lane == a.lane and a.match in aid
            ]
        if a.op == "view":
            data = visible_turns(
                log,
                a.attempt,
                actions=a.actions,
                reasoning=a.provider_reasoning,
                complete=a.all_private,
            )
            private_write(a.out, data)
            return {"events": len(data["events"]), "head": data["hash"]}
        if a.op == "extra":
            from .scoring import external

            return external(log, a.attempt, json.loads(a.annotation.read_bytes()))
        if a.op in ("length", "traits", "activity"):
            if a.op == "activity":
                from .activity import attach
            else:
                from .scoring import attach

            counts = Counter()
            for aid, lane, run, n in log.attempts():
                if lane != a.lane:
                    continue
                status = inspect(log, aid)["status"]
                counts[status] += 1
                if status == "complete":
                    (attach_metrics if a.op == "length" else attach)(log, aid)
            return dict(counts)
        if a.op == "retire":
            return log.retire(a.attempt, a.head, a.reason, a.reviewer)
        annotation = json.loads(a.annotation.read_text())
        require(annotation.pop("head") == log.trace(a.attempt)[-1]["hash"], "Review is stale")
        return cast(log, a.attempt, **annotation)


if __name__ == "__main__":
    print(json.dumps(main(), indent=2, sort_keys=True))
