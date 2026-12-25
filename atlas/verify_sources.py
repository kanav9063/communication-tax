"""Offline crosswalk. Run with a read-only copy of the pinned benchmark inputs.
Only this optional independent check needs Polars. Never commits original tasks.
"""

import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from comtax.ledger import digest


def check(x, msg):
    if not x:
        raise ValueError(msg)


def filehash(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def csvrows(p):
    return list(csv.DictReader(p.open()))


def main(root, archive=False):
    import polars as pl

    pools = {}
    for r in csvrows(Path("catalog/matrix_tasks.csv")):
        pools.setdefault(r["setting"], set()).add(r["task_id"])
    proof = {}
    hashes = {}

    def src(f):
        p = root / f
        hashes[
            p.name
            if p.name not in ("tasks.json", "tech_support_manual.md", "main_policy.md")
            else p.parent.name + "/" + p.name
        ] = filehash(p)
        return p

    ver, dia = [
        {t["instance_id"]: t for t in pl.read_parquet(src(f + ".parquet")).to_dicts()}
        for f in ("verified", "dialogue")
    ]
    check(len(ver) == 500 and ver.keys() == dia.keys(), "SWE IDs")
    for k in (
        "repo",
        "version",
        "base_commit",
        "environment_setup_commit",
        "patch",
        "test_patch",
        "FAIL_TO_PASS",
        "PASS_TO_PASS",
        "difficulty",
    ):
        check(all(ver[i][k] == dia[i][k] for i in ver), f"SWE {k}")
    hard = {i for i, t in ver.items() if t["difficulty"] in ("1-4 hours", ">4 hours")}
    check(hard == pools["verified"] == pools["opening"] == pools["dialogue"], "paired 45")
    check(
        all(
            dia[i]["full_problem_statement"] == ver[i]["problem_statement"]
            and dia[i]["problem_statement"].strip()
            and dia[i]["problem_statement"] != ver[i]["problem_statement"]
            and dia[i]["persona"].strip()
            for i in hard
        ),
        "Incomplete Dialogue crosswalk",
    )
    all_tests = {
        i: {k: json.loads(ver[i][k]) for k in ["FAIL_TO_PASS", "PASS_TO_PASS"]} for i in hard
    }
    check(all(t["FAIL_TO_PASS"] for t in all_tests.values()), "No fail-to-pass tests")
    frozen = {
        i: dict(
            repo=ver[i]["repo"],
            base=ver[i]["base_commit"],
            setup=ver[i]["environment_setup_commit"],
            difficulty=ver[i]["difficulty"],
            full=digest(ver[i]["problem_statement"]),
            opening=digest(dia[i]["problem_statement"]),
            persona=digest(dia[i]["persona"]),
            tests=digest(all_tests[i]),
            test_patch=digest(ver[i]["test_patch"]),
            gold=digest(ver[i]["patch"]),
            target=len(all_tests[i]["FAIL_TO_PASS"]),
            regression=len(all_tests[i]["PASS_TO_PASS"]),
        )
        for i in hard
    }
    check(
        frozen == json.loads(Path("catalog/swe-lock.json").read_bytes()), "Issue crosswalk changed"
    )
    hashes["verified_dialogue/selected"] = digest(frozen)
    for s in ["verified", "dialogue", "opening"]:
        proof[s] = dict(
            check="IDs, commits, test patches and both test lists match across 500 issues. All 45 issues rated at least one hour are included.",
            n=len(hard),
        )
    pro = set(src("hard51.txt").read_text().splitlines())
    check(pro == pools["pro"] and len(pro) == 51, "HARD-51")
    check(
        not {
            r["repo"] for r in csvrows(Path("catalog/coding_tasks.csv")) if r["instance_id"] in pro
        }
        & {t["repo"] for t in ver.values()},
        "repo overlap",
    )
    files = Path("catalog/pro-v2.sha256").read_text().splitlines()
    upstream = {rel: h for h, rel in (line.split("  ", 1) for line in files)}
    check(
        len(upstream) == 511 and upstream["hard51_ids.txt"] == hashes["hard51.txt"], "Pro manifest"
    )
    for i in pro:
        check(
            sum(p.startswith("tasks/" + i + "/") for p in upstream) == 10, "Missing Pro artifacts"
        )
    hashes["pro-v2/selected_release_checksums"] = digest(upstream)
    proof["pro"] = dict(
        check="51 identifiers match the HARD-51 list. Its repositories do not overlap Verified.",
        n=51,
    )
    tbase = (
        "tau2-bench/" if (root / "tau2-bench").is_dir() else "probe5/src/tau2-bench/"
    ) + "data/tau2/domains/"
    telecom = {r["id"] for r in json.loads(src(tbase + "telecom/tasks.json").read_text())}
    bank_legacy = {
        r["id"]: r for r in json.loads(src(tbase + "banking_knowledge/tasks.json").read_text())
    }
    bk = root / tbase / "banking_knowledge"
    native = {}
    for f in sorted((bk / "tasks").glob("task_*.json")):
        row = json.loads(f.read_text())
        check(f.stem == row["id"] and row["id"] not in native, "Native banking ID")
        native[row["id"]] = row
    banking = set(native)
    check(banking == set(bank_legacy), "Banking versions disagree on membership")
    changes = sum(native[k] != bank_legacy[k] for k in native)
    actions = sum(
        native[k]["evaluation_criteria"]["actions"]
        != bank_legacy[k]["evaluation_criteria"]["actions"]
        for k in native
    )
    check((changes, actions) == (13, 3), "Unexpected Banking revision")
    for d in ["tasks", "documents", "prompts"]:
        files = {
            p.relative_to(bk).as_posix(): filehash(p)
            for p in sorted((bk / d).rglob("*"))
            if p.is_file()
        }
        check(files, "No Banking " + d)
        hashes["banking_knowledge/" + d + "/tree"] = digest(files)
    for f in ["banking_knowledge/db.json", "telecom/db.toml", "telecom/user_db.toml"]:
        hashes[f] = filehash(root / tbase / f)
    tmap = {
        k: v
        for k, v in json.loads(Path("../experiments/telecom/tasks.json").read_text()).items()
        if k.startswith("T")
    }
    ids = json.loads(Path("catalog/telecom-order.json").read_text())
    raw = "".join(tmap[i] + "\n" for i in ids).encode()
    if archive:
        check(raw == (root / "told1206/confirm154_ids.txt").read_bytes(), "Original order changed")
    hashes["confirm154_ids.txt"] = hashlib.sha256(raw).hexdigest()
    restrict = sorted(raw.decode().splitlines())
    check(
        set(tmap) == pools["published"] == pools["revised"]
        and set(tmap.values()) <= telecom
        and [tmap[i] for i in sorted(tmap)] == restrict,
        "Telecom ID crosswalk",
    )
    check(
        banking - pools["bank"] == {"task_102"} and not pools["bank"] - banking, "bank membership"
    )
    check(
        any(
            r["setting"] == "bank" and r["task"] == "task_005"
            for r in csvrows(Path("../data/benchmarks/attempts.csv"))
        ),
        "bank 005",
    )
    proof["bank"] = dict(
        check="96 of 97 source IDs. The native loader reads individual files. 13 differ from the combined JSON and three change reference actions. Keep task_005 and track the legacy exclusion of task_102.",
        n=96,
    )
    chosen = {
        r["id"]: r
        for r in json.loads((root / tbase / "telecom/tasks.json").read_text())
        if r["id"] in restrict
    }
    assertions = Counter(
        a["func_name"] for r in chosen.values() for a in r["evaluation_criteria"]["env_assertions"]
    )
    check(
        assertions
        == {
            "assert_can_send_mms": 140,
            "assert_mobile_data_status": 14,
            "assert_internet_speed": 14,
            "assert_data_refueling_amount": 73,
        },
        "Telecom task mix",
    )
    proof["published"] = dict(
        check=f"All 154 T identifiers map to the archived tasks and occur in the {len(telecom):,}-task source pool.",
        n=154,
    )
    manual = src(tbase + "telecom/tech_support_manual.md").read_text()
    policy = src(tbase + "telecom/main_policy.md").read_text()
    edits = json.loads(Path("../experiments/telecom/manual_edits.json").read_text())
    for a, b in edits:
        check(manual.count(a) + policy.count(a) == 1, "Ambiguous manual edit")
        manual = manual.replace(a, b)
        policy = policy.replace(a, b)
    for name, text in [("tech_support_manual.md", manual), ("main_policy.md", policy)]:
        if archive:
            check(
                text == (root / "probe5/tau2/g1/policy_fixed" / name).read_text(),
                "Archived manual mismatch",
            )
        hashes["policy_fixed/" + name] = hashlib.sha256(text.encode()).hexdigest()
    check(len(edits) == 7, "new manual mismatch")
    proof["revised"] = dict(
        check="The same 154 cases. Six manual edits and one payment policy edit exactly reproduce the archived revision.",
        n=154,
    )
    splits = {
        k: [json.loads(x)["task_id"] for x in src("base_" + k + ".jsonl").read_text().splitlines()]
        for k in ["train", "test"]
    }
    check(
        len(set(splits["train"] + splits["test"])) == 100
        and set(splits["train"] + splits["test"]) == pools["car"],
        "CAR IDs",
    )
    proof["car"] = dict(
        check="50 train and 50 test IDs. Splits are disjoint. Report them separately and label the full 100 as pooled.",
        n=100,
    )
    check(splits == json.loads(Path("catalog/car-splits.json").read_bytes()), "CAR fold changed")
    from comtax.plan import read
    from comtax.sql_catalog import archived, registry

    frozen = read("source-receipt.json")
    catalog = registry(root)
    if archive:
        check(archived(root) == catalog, "Canonical SQL mismatch")
    sql = {}
    for k, tag in (
        ("sql", "fi__claude-haiku-5-5__base__full_info"),
        ("hil", "deep__claude-haiku-5-5__base__ask_human"),
    ):
        name = "instances__" + tag + ".json"
        if archive:
            ls = json.loads(src("night1204/hil/tasks/sql_tasks/" + name).read_text())
        else:
            # Archived byte digests include absolute paths. Instead compare all canonical records
            # to sql-lock.json above and retain all other original byte checks.
            frozen["inputs"].pop(name)
            ls = list(catalog.values())
        sql[k] = {r["problem_statement"]["id"]: r["problem_statement"] for r in ls}
        check(len(ls) == 30 and set(sql[k]) == pools[k], "SQL mode")
    for k in ("ground_truth_query", "database_name"):
        check(all(x[k] == sql["hil"][i][k] for i, x in sql["sql"].items()), "SQL " + k)
    for k in sql:
        proof[k] = dict(
            check="All 30 issue IDs, reference queries and databases match across both archived modes.",
            n=30,
        )
    result = dict(
        inputs=hashes,
        settings=proof,
        tasks=sum(x["n"] for x in proof.values()),
        matched_units=len(pro) + len(hard) + 154 + 96 + 30 + 100,
    )
    check(result == frozen, "Source receipt changed")
    print("Archived bytes" if archive else "Portable SQL records", digest(catalog))
    print(
        "Source check",
        result["tasks"],
        "rows,",
        result["matched_units"],
        "matched units,",
        digest(result),
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), "--archive" in sys.argv)
