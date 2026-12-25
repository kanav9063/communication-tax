"""Single-use, append-only manifests for private cross-worker copies.

Pick sealed journals on the source, transfer the listed files to a new private
directory on a different server, and check them there. Only the destination
receipt acknowledges a copy. An unfinished transfer never suppresses a later one.
No model access, routing decisions, grading or publication here.
"""

import argparse
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from comtax.ledger import digest
from comtax.plan import require
from comtax.site import private_write
from ops import postclose
from ops.reconcile import EVIDENCE, fingerprint

VERSION = "comtax.copy/1"
NAME = re.compile(r"[a-z0-9][-a-z0-9.]*")
WORKERS = (2, 3, 4, 5)


def protocol(origin, destination, key):
    require(origin in WORKERS and destination in WORKERS and origin != destination, "Bad endpoints")
    require(NAME.fullmatch(key) and ".." not in key, "Unsafe copy ID")
    return dict(schema=VERSION, origin=origin, destination=destination, key=key)


def member(path):
    pieces = Path(path).parts
    require(
        pieces and all(NAME.fullmatch(k) and ".." not in k for k in pieces),
        "Unexpected replica name",
    )
    require(
        (len(pieces) == 3 and pieces[0] == "runs" and pieces[-1] in EVIDENCE + postclose.EXTRA)
        or (len(pieces) == 2 and pieces[0] in ("decisions", "incidents") and path.endswith(".json"))
        or (
            len(pieces) == 3
            and pieces[0] == "batches"
            and pieces[-1]
            in ("decision.json", "order.json", "evidence.json", "summary.json", "parents.json")
        ),
        "Unknown file kind",
    )
    return path


def check_file(root, name):
    path = root
    for component in Path(member(name)).parts:
        path = path / component
        require(not path.is_symlink(), "Unexpected link")
    return fingerprint(path)


def receipt(data):
    return dict(
        **protocol(data["origin"], data["destination"], data["key"]),
        manifest=digest(data),
        files=len(data["files"]),
        size=data["size"],
        attempts=len(data["runs"]),
    )


def accepted(history, origin):
    """Rebuild local acknowledgement state from actual remote verification receipts."""
    saved = {}
    for ack in sorted(history.glob("*/accepted.json")):
        data = json.loads((ack.parent / "manifest.json").read_bytes())
        require(data["origin"] == origin and data["key"] == ack.parent.name, "Wrong source history")
        require(json.loads(ack.read_bytes()) == receipt(data), "Inconsistent acknowledgement")
        for k, v in data["files"].items():
            require(saved.setdefault(k, v) == v, "Inconsistent previous copy")
    return saved


def prepare(source, history, origin, destination, key, *, now=None, limit=None):
    record = protocol(origin, destination, key)
    saved = accepted(history, origin)
    cutoff = (time.time() if now is None else now) - 5
    files, runs, size = {}, [], 0
    root = source / "runs"
    require(root.is_dir() and not root.is_symlink(), "Missing source")
    for r in sorted(root.glob("*/receipt.json")):
        if r.stat().st_mtime > cutoff or r.relative_to(source).as_posix() in saved:
            continue
        payload = json.loads(r.read_bytes())
        require(payload["lane"] == "study" and payload["run"] == r.parent.name, "Wrong identity")
        extras = postclose.evidence_names(r.parent)
        if (
            payload.get("worker_error") == "TimeoutExpired"
            or (
                payload.get("audit", {}).get("status") == "complete"
                and postclose.deadline_candidate(payload)
            )
        ) and not extras:
            continue  # Waiting for a read-only replay or a separate incident decision.
        if extras:
            postclose.read_receipt(r.parent)
        for name in EVIDENCE + extras:
            p = r.parent / name
            rel = p.relative_to(source).as_posix()
            files[rel] = check_file(source, rel)
            size += p.stat().st_size
        runs.append(r.parent.name)
        if limit is not None and len(runs) == limit:
            break
    for pattern in ("batches/*/*.json", "decisions/*.json", "incidents/*.json"):
        for p in sorted(source.glob(pattern)):
            rel = p.relative_to(source).as_posix()
            if p.parent.name.endswith("-dry") or rel in saved or p.stat().st_mtime > cutoff:
                continue
            files[rel] = check_file(source, rel)
            size += p.stat().st_size
    record.update(utc=datetime.now(timezone.utc).isoformat(), runs=runs, files=files, size=size)
    folder = history / key
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    private_write(folder / "manifest.json", record)
    with (folder / "paths").open("xb") as stream:
        for name in files:
            stream.write(name.encode() + b"\0")
    return receipt(record)


def verify(source, manifest, origin, destination, key):
    data = json.loads(manifest.read_bytes())
    require(
        all(data[k] == v for k, v in protocol(origin, destination, key).items()),
        "Incorrect destination",
    )
    paths = {p for p in data["files"] if p.startswith("runs/")}
    require(
        paths
        == {
            "runs/" + r + "/" + f
            for r in data["runs"]
            for f in EVIDENCE + postclose.evidence_names(source / "runs" / r)
        }
        and len(data["runs"]) == len(set(data["runs"])),
        "Missing or repeated attempt",
    )
    size = 0
    for name, expected in data["files"].items():
        require(check_file(source, name) == expected, "Copy differs from source manifest")
        size += (source / name).stat().st_size
    require(size == data["size"], "Size mismatch")
    return receipt(data)


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["prepare", "verify"])
    p.add_argument("source", type=Path)
    p.add_argument("folder", type=Path)
    p.add_argument("origin", type=int)
    p.add_argument("destination", type=int)
    p.add_argument("key")
    p.add_argument("--limit", type=int)
    a = p.parse_args()
    ids = (a.origin, a.destination, a.key)
    if a.action == "prepare":
        require(a.limit is None or a.limit > 0, "Invalid snapshot size")
        record = prepare(a.source, a.folder, *ids, limit=a.limit)
    else:
        record = verify(a.source, a.folder / "manifest.json", *ids)
        private_write(a.folder / "accepted.json", record)
    print(json.dumps(record, sort_keys=True))


if __name__ == "__main__":
    main()
