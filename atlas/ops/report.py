"""Offline integrity checks and paired reports for an explicitly selected snapshot."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from comtax.plan import require
from comtax.site import plan_hash, private_write
from evaluation.contrasts import analyze, pool
from ops.intake import inventory
from ops.packet_review import review


def checked_report(paths, *, expected):
    """Refuse a partial transfer even if all files that arrived have valid checksums."""
    paths = list(paths)
    require(expected > 0 and len(paths) > 0, "Empty snapshot")
    require(len({p.resolve() for p in paths}) == len(paths), "Duplicate review file")
    before = sorted(sha256(p.read_bytes()).hexdigest() for p in paths)
    index, counts = pool(paths)
    require(counts["all"] == expected, "Snapshot count differs from independent custody manifest")
    after = sorted(sha256(p.read_bytes()).hexdigest() for p in paths)
    require(before == after, "Input changed while reading")
    output = analyze(index)
    roster = {
        k: sum(x[k] for x in output["arms"].values())
        for k in ("planned", "closed", "complete", "postclose")
    }
    require(roster["closed"] == counts["active"], "Inconsistent scope")
    require(roster["planned"] == inventory()["records"], "Changed plan")
    return dict(output, plan=plan_hash(), snapshot=counts, roster=roster, sources=after)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_subparsers(dest="command", required=True)
    for k in ("check", "contrast"):
        c = mode.add_parser(k)
        if k == "check":
            c.add_argument("--vault", required=True, type=Path)
        c.add_argument(
            "--expected",
            required=True,
            type=int,
            help="Closed attempts, including retired IDs, as counted independently",
        )
        c.add_argument("--out", required=True, type=Path)
        c.add_argument("inputs", nargs="+", type=Path)
    args = ap.parse_args()
    require(not args.out.exists(), "Use a new output path for each snapshot")
    if args.command == "check":
        require(all(p.is_dir() for p in args.inputs), "Missing export directory")
        sources = [p for root in args.inputs for p in root.glob("*.json")]
        report = review(args.vault, sources)
        counts = report["counts"]
        require(counts["all"] == args.expected, "Input mismatch")
    else:
        report = checked_report(args.inputs, expected=args.expected)
        counts = report["roster"]
    private_write(args.out, report)
    print(json.dumps(counts, sort_keys=True))


if __name__ == "__main__":
    main()
