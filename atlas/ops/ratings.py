"""Private blind review of a matched block of *existing* trials. No network access.

The input directory contains private scoring copies, never worker journals. Only
'reader.json' belongs in the reader interface. The local manifest is used to
rebuild every ticket before a new grade is accepted.
"""

import argparse
import json
import os
from collections import Counter
from pathlib import Path

from comtax.ledger import Ledger, digest
from comtax.plan import by_id, require
from comtax.site import private_write
from evaluation.preferences import LANGUAGES, packets, rate, rubric, validate_answer
from ops.lineage import targets

VERSION = "comtax.review/1"


def load(path):
    return json.loads(path.read_bytes())


def assignment(files, run, lane):
    expected = by_id(run)
    source = files / (run + ".sqlite")
    if not source.is_file():
        return None, "unavailable"
    with Ledger(source, read_only=True) as log:
        log.quick_check()
        active = targets(log, run)
        require(len(active) == 1, "Resolve multiple attempts explicitly before review")
        aid, kind, name, _ = active[0]
        require((kind, name) == (lane, run), "Wrong evidence lane or run")
        trace = log.trace(aid)
        require(trace[0]["payload"]["meta"]["assignment"] == expected, "Wrong recorded assignment")
        if trace[-1]["kind"] != "finish":
            return None, "incomplete"
        return trace, "complete"


def build(files, *, runs, goal, lane, seed):
    """One solver and environment. No grade-based selection, implicit substitution or retries."""
    require(lane in ("study", "pilot"), "Select one review lane")
    require(runs and len(runs) == len(set(runs)), "Empty or duplicate assignments")
    require(seed and isinstance(seed, str), "Supply stable shuffle seed")
    identities = [by_id(run) for run in runs]
    require(len({(row["setting"], row["model"]) for row in identities}) == 1, "Mixing strata")
    groups = {}
    for row in identities:
        groups.setdefault((row["task"], row["repeat"]), set()).add(row["arm"])
    require(len({frozenset(arms) for arms in groups.values()}) == 1, "Unbalanced assignment list")
    blind = []
    index = {}
    for name in sorted(runs):
        trace, status = assignment(files, name, lane)
        item = dict(status=status, tickets=[])
        if trace:
            item["head"] = trace[-1]["hash"]
            for packet, _ in packets(trace, goal):
                blind.append(packet)
                item["tickets"].append(packet["ticket"])
            if not item["tickets"]:
                item["status"] = "no_edited_reply" if goal == "fidelity" else "no_reply"
        index[name] = item
    blind.sort(key=lambda p: digest([VERSION, seed, p["ticket"]]))
    require(len(blind) == len({v["ticket"] for v in blind}), "Ticket collision")
    return {
        "schema": VERSION,
        "lane": lane,
        "seed": seed,
        "goal": goal,
        "index": index,
        "rubric": digest(rubric(goal)),
        "reader": digest(blind),
    }, blind


def write_pack(files, dest, **request):
    record, items = build(files, **request)
    dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    private_write(dest / "index.json", record)
    private_write(dest / "reader.json", items)
    private_write(
        dest / "answer-template.json",
        [
            dict(
                ticket=p["ticket"],
                rating=None,
                reason="",
                note="",
                quote="",
                **({"source_quote": ""} if "source" in p else {}),
            )
            for p in items
        ],
    )
    return dict(
        tickets=len(items), status=dict(Counter(v["status"] for v in record["index"].values()))
    )


def response_map(items, answers):
    require(isinstance(answers, list) and items, "No response list or empty review")
    index = {v["ticket"]: v for v in answers}
    require(
        len(answers) == len(index) == len(items) and set(index) == {p["ticket"] for p in items},
        "Answer every assigned ticket exactly once, including null judgments",
    )
    normalized = {}
    for packet in items:
        key = packet["ticket"]
        answer = dict(index[key])
        if "source" in packet:
            excerpt = answer.pop("source_quote", None)
            require(
                isinstance(excerpt, str)
                and excerpt in packet["source"]
                and (answer["rating"] is None or excerpt.strip()),
                "Cite the source draft",
            )
            answer["note"] += f"\nSource excerpt {excerpt!r}"
        validate_answer(answer, packet)
        normalized[key] = answer
    return normalized


def grade(files, pack, answers, output, *, reviewer, bilingual=False, version="1"):
    """Validate the entire set first. Create new annotated ledgers, with no source writes."""
    expected = load(pack / "index.json")
    goal = expected["goal"]
    require(goal not in LANGUAGES or bilingual, "Require language-capable reviewer")
    require(
        reviewer.startswith(("judge/", "human/")) and reviewer.split("/", 1)[1].strip(),
        "Name the reader",
    )
    now, items = build(
        files,
        runs=sorted(expected["index"]),
        goal=goal,
        lane=expected["lane"],
        seed=expected["seed"],
    )
    require(now == expected and load(pack / "reader.json") == items, "Changed evidence or rubric")
    answer_list = load(answers)
    normalized = response_map(items, answer_list)
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    decisions = {}
    for name, v in now["index"].items():
        if not v["tickets"]:
            continue
        target = output / (name + ".sqlite")
        with Ledger(files / (name + ".sqlite"), read_only=True) as log:
            log.backup(target)
        with Ledger(target) as writer:
            [(aid, _, _, _)] = writer.attempts()
            require(writer.trace(aid)[-1]["hash"] == v["head"], "Changed evidence head")
            score = rate(
                writer,
                aid,
                goal,
                [normalized[k] for k in v["tickets"]],
                reviewer,
                version=version,
                bilingual=bilingual,
            )
            saved = next(q for q in writer.scores(aid) if q["id"] == score)
            decisions[name] = dict(id=score, met=saved["value"], head=v["head"])
    result = dict(
        pack=digest(now),
        reviewer=reviewer,
        version=version,
        bilingual=bilingual,
        answers=digest(answer_list),
        decisions=decisions,
    )
    private_write(output / "receipt.json", result)
    return dict(tickets=len(answer_list), episodes=len(decisions))


def agreement(items, left, right):
    """Compare two readings of the same messages. Descriptive only, no turn-level p-values."""
    a, b = [response_map(items, x) for x in (left, right)]
    observed = [(a[t]["rating"], b[t]["rating"]) for t in a]
    pairs = [(x, y) for x, y in observed if x is not None and y is not None]
    n = len(pairs)
    tab = [[0] * 5 for _ in range(5)]
    for x, y in pairs:
        tab[x][y] += 1
    # Linear weighted kappa is undefined when both reviewers give one constant rating.
    left_counts = Counter(x for x, _ in pairs)
    right_counts = Counter(y for _, y in pairs)
    error = sum(abs(x - y) for x, y in pairs)
    expected = sum(
        abs(x - y) * cx * cy for x, cx in left_counts.items() for y, cy in right_counts.items()
    )
    return dict(
        tickets=len(a),
        jointly_rated=n,
        both_null=sum(x is None and y is None for x, y in observed),
        one_null=sum((x is None) != (y is None) for x, y in observed),
        null_reasons_agree=sum(
            x["rating"] is None and x["reason"] == b[t]["reason"] for t, x in a.items()
        ),
        confusion=tab,
        exact=sum(x == y for x, y in pairs) / n if n else None,
        absolute_error=error / n if n else None,
        linear_kappa=1 - error * n / expected if expected else None,
        pass_agreement=sum((x >= 3) == (y >= 3) for x, y in pairs) / n if n else None,
    )


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    create = sub.add_parser("prepare")
    create.add_argument("files", type=Path)
    create.add_argument("pack", type=Path)
    create.add_argument("--lane", choices=["study", "pilot"], required=True)
    create.add_argument("--goal", required=True)
    create.add_argument("--seed", required=True)
    create.add_argument(
        "--runs", required=True, type=Path, help="Private JSON array of full assignment IDs"
    )
    record = sub.add_parser("record")
    for key in ("files", "pack", "answers", "output"):
        record.add_argument(key, type=Path)
    record.add_argument("--reviewer", required=True)
    record.add_argument("--version", default="1")
    record.add_argument("--bilingual", action="store_true")
    compare = sub.add_parser("agreement")
    for key in ("pack", "a", "b"):
        compare.add_argument(key, type=Path)
    args = cli.parse_args()
    if args.action == "prepare":
        result = write_pack(
            args.files,
            args.pack,
            runs=load(args.runs),
            goal=args.goal,
            lane=args.lane,
            seed=args.seed,
        )
    elif args.action == "record":
        result = grade(
            args.files,
            args.pack,
            args.answers,
            args.output,
            reviewer=args.reviewer,
            bilingual=args.bilingual,
            version=args.version,
        )
    else:
        items = load(args.pack / "reader.json")
        require(load(args.pack / "index.json")["reader"] == digest(items), "Reader set changed")
        result = agreement(items, load(args.a), load(args.b))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
