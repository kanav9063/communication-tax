"""A point-in-time check on a running worker. No writes to study data or job control.

Treat a missing process, an inactive journal and an incomplete receipt as
separate signals. Only the full census and restored grade replay certify results.
"""

import argparse
import json
import os
import shutil
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from comtax.ledger import digest
from comtax.placement import table
from comtax.plan import cells, method, read, require
from comtax.routing import plan_hash
from comtax.site import private_write
from ops import postclose
from ops.copies import accepted
from ops.intake import CHANGE, active, paused
from ops.lineage import sufficient_count
from ops.reconcile import CORE


def cohort(row, r):
    return ".".join([row["setting"], row["model"], row["wave"], str(r), row["method"]])


def expected(worker):
    """Enumerate assignments without loading benchmark data or any provider."""
    tasks = {}
    retired = set()
    for c in cells():
        for ordinal, pair in enumerate(table()[c["setting"] + "." + c["model"]], 1):
            if str(worker) not in pair:
                continue
            r = pair.index(str(worker)) + 1
            key = f"{c['cell']}.{ordinal:03d}.{r}"
            require(key not in tasks and key not in retired, "Repeated assignment")
            if active(c):
                tasks[key] = cohort(c, r)
            else:
                retired.add(key)
    limits = read("checks/enrollment.json")["workers"][str(worker)]
    require(len(tasks) == limits["solver"] + limits["conditional"], "Placement changed")
    return tasks, retired


def load(path):
    return json.loads(path.read_bytes())


def open_age(folder, now):
    # Include the WAL, which is updated even when the base database hasn't changed.
    times = [folder.stat().st_mtime]
    for name in ("run.sqlite", "run.sqlite-wal", "worker.log", "job.json", "copy.sqlite"):
        try:
            times.append((folder / name).stat().st_mtime)
        except FileNotFoundError:
            pass
    return max(0, int(now - max(times)))


def is_running(path):
    """Only inspect the PID written for this job. Never read command line arguments."""
    try:
        pid = int(path.read_text())
        if pid < 1:
            return False
        os.kill(pid, 0)
        return (Path("/proc") / str(pid) / "stat").read_text().rsplit(")", 1)[-1].split()[0] != "Z"
    except (ProcessLookupError, ValueError, FileNotFoundError, PermissionError, IndexError):
        return False


def queues(root, worker, known):
    pending, problems, batches = {}, [], {}
    for path in sorted((root / "batches").glob("*/order.json")):
        b = path.parent
        if b.name.endswith("-dry") or (b / "summary.json").is_file():
            continue
        alive = is_running(root / "log" / (b.name + ".pid"))
        if not alive:
            problems.append(["missing-process", b.name])
        d = load(b / "decision.json")
        require(d["worker"] == worker, "Cross-worker batch")
        # The decision authorizes a maximum. A resumed batch can use fewer workers.
        slots = load(b / "evidence.json")["capacity"]["parallel"]
        require(type(slots) is int and 1 <= slots <= d["limits"]["jobs"], "Invalid launch capacity")
        jobs = load(path)
        waiting = 0
        for j in jobs:
            k = j["run"]
            require(j["metadata"]["worker"] == worker and k in known, "Unassigned order")
            if k in pending:
                problems.append(["duplicate-order", k])
            pending[k] = (b.name, alive)
            if not (root / "runs" / k).exists():
                waiting += 1
        if (root / "log" / (b.name + ".err")).is_file() and (
            root / "log" / (b.name + ".err")
        ).stat().st_size:
            problems.append(["stderr", b.name])
        batches[b.name] = dict(
            alive=alive,
            slots=slots,
            planned=len(jobs),
            waiting=waiting,
            finished=sum(1 for _ in (b / "status").glob("*.json")),
        )
    return pending, batches, problems


def unattended(root, known, seen, pending):
    """Find a drained controller whose remaining IDs have no new owner.

    An ended batch can have lost its last assignment even when every attempt
    it did start is complete. Look at the original order. The newest closed
    batch owns the alert if two interrupted orders overlap.
    """
    available = {r for r in known if r not in seen and not pending.get(r, (None, False))[1]}
    outstanding = []
    files = sorted(
        (root / "batches").glob("*/summary.json"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    for f in files:
        if f.parent.name.endswith("-dry"):
            continue
        summary = load(f)
        if summary.get("drained") or summary.get("done"):
            continue
        order = load(f.parent / "order.json")
        missing = [j["run"] for j in order if j["run"] in available]
        if missing:
            outstanding.append(["unfinished-batch", f.parent.name, len(missing), missing[0]])
            available.difference_update(missing)
    return outstanding


def classify(path, incidents):
    d = postclose.read_receipt(path.parent, full=False)
    run = path.parent.name
    require(d.get("lane") == "study" and d.get("run") == run, "Incorrect receipt")
    a = d.get("audit", {})
    t = d.get("cost", {}).get("total", {})
    billed = "usd_known" in t and not (t.get("missing_response") or t.get("unknown_cost"))
    ok = (
        a.get("status") == "complete"
        and d.get("restored")
        and not d.get("worker_error")
        and not d.get("grading_error")
        and sufficient_count(d, method(run.split(".")[0], run.split(".")[2]))
    )
    if ok and billed and run not in incidents:
        state = "complete"
    elif a.get("status") == "failure" and billed and run in incidents:
        state = "incomplete"
    elif a.get("status") == "failure" and run in incidents and not billed:
        from ops.incidents import UNPRICED

        proof = json.loads((path.parent.parent.parent / "incidents" / (run + ".json")).read_bytes())
        ok = (
            proof["classification"] in UNPRICED
            and proof["receipt"] == digest(d)
            and proof["head"] == a["head"]
            and proof["run"] == run
            and proof["outcome"] is None
            and t.get("unknown_cost") == t.get("missing_response") == 1
        )
        state = "incomplete" if ok else "hold"
    else:
        state = "hold"
    return state, d.get("elapsed_s", 0), t.get("requests", 0), t.get("usd_known", 0), billed


def snapshot(root, worker, *, history=None, now=None, stale=600):
    now = time.time() if now is None else now
    assignments, retired = expected(worker)
    pending, batches, problems = queues(root, worker, assignments.keys() | retired)
    files = accepted(history, worker) if history else {}
    incidents = {p.stem for p in (root / "incidents").glob("*.json")}
    seen = set()
    closed = set()
    ages = []
    bygroup = defaultdict(Counter)
    states = Counter()
    receipts = Counter()
    recent = Counter()
    for run, group in assignments.items():
        bygroup[group]["assigned"] += 1
    for folder in (root / "runs").iterdir():
        run = folder.name
        require(run in assignments or run in retired, "Unassigned attempt")
        require(folder.is_dir() and not folder.is_symlink(), "Unexpected run file")
        seen.add(run)
        path = folder / "receipt.json"
        group = bygroup[assignments.get(run, "retired")]
        if path.is_file() and path.stat().st_mtime < now - 1:
            closed.add(run)
            try:
                kind, seconds, calls, usd, known = classify(path, incidents)
            except (ValueError, OSError, KeyError, TypeError) as e:
                problems.append([type(e).__name__, run])
                kind, seconds, calls, usd, known = "hold", 0, 0, 0, False
            if kind == "hold":
                problems.append(["inspect-receipt", run])
            if not known:
                receipts["unknown"] += 1
            group.update({"seconds": seconds, "usd": usd, "calls": calls})
            receipts.update({"usd": usd, "calls": calls, "closed": 1})
            if path.relative_to(root).as_posix() in files:
                group["replicated"] += 1
                receipts["replicated"] += 1
            age = now - path.stat().st_mtime
            if run not in retired:
                for minutes in (5, 15, 60):
                    if age <= minutes * 60:
                        recent[str(minutes)] += 1
                        if minutes == 60:
                            group["past_hour"] += 1
        else:
            kind = "running"
            age = open_age(folder, now)
            ages.append((age, run))
            if not path.exists() and age > stale:
                problems.append(["inactive-journal", run, age])
            if age > 15 and not pending.get(run, (None, False))[1]:
                problems.append(["orphan", run])
        group[kind] += 1
        if run not in retired:
            states[kind] += 1
    for run, group in assignments.items():
        if run not in seen:
            k = "queued" if pending.get(run, (None, False))[1] else "unstarted"
            bygroup[group][k] += 1
            states[k] += 1
    require(sum(states.values()) == len(assignments), "Missing assignment")
    reserved = paused(root, worker)
    require(reserved <= assignments.keys(), "Unassigned pause")
    conflicts = reserved & (seen | {run for run, (_, live) in pending.items() if live})
    for run in sorted(conflicts):
        problems.append(["paused-work-active", run])
    reserved -= conflicts
    for run in reserved:
        bygroup[assignments[run]]["paused"] += 1
    problems.extend(unattended(root, assignments, seen | reserved, pending))
    for name in incidents - closed:
        if not (root / "runs" / name / "receipt.json").exists():
            problems.append(["orphan-incident", name])
    for name in files:
        if (
            name.startswith("runs/")
            and name.endswith("/receipt.json")
            and name.split("/")[1] not in closed
        ):
            problems.append(["missing-source", name])
    if (root / "STOP").exists():
        problems.append(["operator-stop"])
    slots = sum(d["slots"] for d in batches.values() if d["alive"])
    free = shutil.disk_usage(root).free / 1024**3
    available = (
        next(
            int(line.split()[1])
            for line in Path("/proc/meminfo").read_text().splitlines()
            if line.startswith("MemAvailable:")
        )
        / 1024**2
    )
    if free < 545 or available < 56:
        problems.append(["reserve", round(free), round(available)])
    priority = Counter()
    for k, v in bygroup.items():
        if k.split(".")[0] in CORE and ".P0." in k:
            priority.update(v)
    return dict(
        worker=worker,
        time=datetime.fromtimestamp(now, timezone.utc).isoformat(),
        plan=plan_hash(),
        change=digest(CHANGE),
        assigned=len(assignments),
        paused=len(reserved),
        states=dict(states),
        primary=dict(priority),
        groups=dict(bygroup),
        batches=batches,
        slots=slots,
        problems=problems,
        receipts=dict(receipts),
        recent=dict(recent),
        oldest=sorted(ages, reverse=True)[:4],
        disk_gib=round(free),
        memory_gib=round(available),
    )


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("worker", choices=(2, 3, 4, 5), type=int)
    p.add_argument("--history", type=Path)
    p.add_argument("--out", type=Path)
    x = p.parse_args()
    data = snapshot(x.root, x.worker, history=x.history)
    if x.out:
        private_write(x.out, data)
    print(
        json.dumps(
            {k: v for k, v in data.items() if k not in ("groups", "batches", "plan", "change")}
        )
    )


if __name__ == "__main__":
    main()
