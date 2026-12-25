"""Qualify repository issues independently of model outcomes.

A task enters a coding batch only with two native controls tied to that
issue and image. The pilot exercises the adapter on one separate copy, not
on every issue. Hashes in the review link every job to both forms of evidence.
"""

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from comtax.ledger import digest
from comtax.plan import by_id, require
from comtax.release import code_receipt
from comtax.repository import qualified
from ops.qualification import pilot_record, verify_style
from ops.repo_controller import profile


@dataclass(frozen=True)
class Checkout:
    path: Path
    image: str
    memory: int
    cpus: int
    environment: dict

    @property
    def config(self):
        return self.path / "config.json"

    @property
    def tests(self):
        return self.path / "test"


def private_json(p):
    require(
        p.is_file() and not p.is_symlink() and not p.stat().st_mode & 0o077,
        "Expected private local record",
    )
    return json.loads(p.read_bytes())


def load_checkout(args, task, label, *, installed):
    require(re.fullmatch(r"[a-z][a-z0-9]{1,24}", label), "Invalid checkout label")
    folder = args.images / label
    require(not folder.is_symlink() and not (folder / "test").is_symlink(), "Linked checkout")
    origin = private_json(folder / "origin.json")
    cfg = profile(folder / "config.json", args.first)
    require(
        cfg.prefix == args.prefix
        and origin["task"] == task
        and cfg.image == origin["prepared"]
        and re.fullmatch(re.escape(cfg.prefix) + r"-[a-z0-9-]+:local", origin["tag"]),
        "Unreviewed image or checkout",
    )
    if installed:
        result = subprocess.run(
            ["docker", "image", "inspect", "--format", "{{.Id}}", origin["tag"]],
            stdout=subprocess.PIPE,
            timeout=30,
            text=True,
            check=True,
        )
        require(result.stdout.strip() == cfg.image, "Installed checkout changed")
    info, receipt = qualified(args.inputs, args.setting, task, cfg, folder / "test")
    if args.setting != "pro":
        require(
            origin["version"] == "solver-python-v1" and origin["base"] == info["base"],
            "No solver interpreter validation for this checkout",
        )
    require(info["qualification"] == digest(receipt), "Image controls changed")
    env = dict(
        identity=info,
        origin=digest(origin),
        configuration=receipt["profile"],
        controls=receipt["checks"],
        targets=receipt["targets"],
        regressions=receipt["regressions"],
    )
    return Checkout(folder, cfg.image, cfg.memory, cfg.cpus, env)


def check_routes(setting, model, rows):
    """Match base and direct prompts, plus a live message editor for dialogue."""
    require(
        rows and all((r["setting"], r["model"]) == (setting, model) for r in rows),
        "Different pilot population",
    )
    require(len({r["run"] for r in rows}) == len(rows), "Repeat pilot ID")
    needed = {"base", "cap10"}
    if setting == "dialogue":
        needed.add("cap10-silent")
    require(
        any(
            needed <= {r["arm"] for r in rows if (r["task"], r["repeat"]) == pair}
            for pair in {(r["task"], r["repeat"]) for r in rows}
        ),
        "Missing matched repository pilot routes",
    )


def validate_pilots(args, decision, row):
    pilots = [by_id(run) for run in decision["pilots"]]
    check_routes(args.setting, args.model, pilots)
    verify_style(row, args.style, pilots)
    records = []
    sources = {}
    for item in pilots:
        run, task = item["run"], item["task"]
        if task not in sources:
            sources[task] = load_checkout(
                args, task, decision["pilot_images"][task], installed=False
            )
        checkout = sources[task]
        meta = private_json(args.pilots / run / "job.json")["metadata"]
        identity = checkout.environment["identity"]
        require(
            meta["benchmark_rev"] == digest(identity)
            and meta["controls"] == identity["qualification"]
            and meta["operator_runtime"] == code_receipt(),
            "Pilot controls differ",
        )
        d = private_json(args.pilots / run / "receipt.json")
        require(
            not d.get("grading_error") and d.get("score_count", 0) > 10, "Pilot metrics missing"
        )
        proof = pilot_record(args.pilots, args.replica, run, checkout.image)
        require(proof["calls"] > 0, "Pilot never reached a provider")
        if item["arm"] == "cap10-silent":
            require(d["audit"]["calls"].get("communicator", 0) > 0, "No edited message in pilot")
        records.append(dict(proof, environment=digest(checkout.environment)))
    return records
