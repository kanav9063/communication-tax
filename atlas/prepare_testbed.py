"""Give the agent the same installed Python environment as the Verified evaluator.

The evaluator activates testbed in its own script. A non-login agent shell does
not. Derive a new image from this task's prepared image and verify its default
interpreter in a fresh container. Then requalify both controls independently.
"""

import argparse
import json
import os
import re
from dataclasses import asdict, replace
from pathlib import Path

from align_verified import MODE_ONLY, SPHINX_PATCHES, command
from comtax.checkout import Box, Config
from comtax.ledger import digest
from comtax.plan import require
from comtax.repository import pin_clean_base
from comtax.site import private_write

ENV_BIN = "/opt/miniconda3/envs/testbed/bin"
VERSION = "solver-python-v1"


def verify_source(cfg, record):
    cfg.check()
    align = (
        record["version"] == "setuptools-alignment-v1"
        or (
            record["version"] == "sphinx-setup-alignment-v1"
            and record["task"] in SPHINX_PATCHES
            and record.get("reporting") == {"PYTEST_ADDOPTS": "-rA"}
        )
        or (record["version"] == "mode-alignment-v1" and record["task"] in MODE_ONLY)
    )
    require(
        (align or (record["version"] == "ownership-v1" and record["setting"] == "verified"))
        and cfg.workdir == "/testbed"
        and (align or (record["workdir"], record["user"]) == (cfg.workdir, cfg.user))
        and cfg.image in (record.get("config"), record["prepared"])
        and re.fullmatch(re.escape(cfg.prefix) + r"-[a-z0-9-]+:local", record["tag"]),
        "Only an identified local Verified image can be prepared",
    )


def check_shell(box, *, activate, runner="pytest"):
    setup = "source /opt/miniconda3/bin/activate testbed || exit 1\n" if activate else ""
    commands = {
        "pytest": ("command -v pytest", ENV_BIN + "/pytest", "pytest.__version__"),
        "sympy": ("test -x bin/test && echo bin/test", "bin/test", "sympy.__version__"),
        "django": (
            "test -r tests/runtests.py && echo tests/runtests.py",
            "tests/runtests.py",
            "django.get_version()",
        ),
    }
    require(runner in commands, "Unknown runner")
    command_check, expected, version = commands[runner]
    code = (
        f"import sys,{runner};print(sys.executable);print(sys.version.split()[0]);print({version})"
    )
    out = box.checked(
        ["/bin/bash", "--noprofile", "--norc", "-s"],
        data=setup + "set -e\ncommand -v python\n" + command_check + '\npython -c "' + code + '"\n',
    )
    r = out.strip().splitlines()
    require(
        len(r) == 5
        and r[:3]
        == [
            ENV_BIN + "/python",
            expected,
            ENV_BIN + "/python",
        ]
        and all(re.fullmatch(r"[0-9][.a-zA-Z0-9+-]*", v) for v in r[3:]),
        "Wrong Python or test runner environment",
    )
    return {"python": r[3], runner: r[4]}


def prepare(source, dest, number):
    require(source.is_dir() and not dest.exists(), "Use a new directory")
    record = json.loads((source / "origin.json").read_bytes())
    task = record["task"]
    cfg = Config(**json.loads((source / "config.json").read_bytes()))
    verify_source(cfg, record)
    require(
        command("image", "inspect", "--format", "{{.Id}}", record["tag"]) == cfg.image,
        "Prepared image identity changed",
    )
    dest.mkdir(mode=0o700, parents=True)
    label = f"{cfg.prefix}-testbed-{number}:local"
    require(
        not command("image", "ls", "--quiet", "--filter", "reference=" + label), "New tag required"
    )
    with Box(replace(cfg, number=number, seconds=260), dest) as box:
        base = pin_clean_base(box, "verified", task)
        tree = box.git("rev-parse", "HEAD^{tree}").strip()
        runner = {"sympy": "sympy", "django": "django"}.get(task.split("__")[0], "pytest")
        tools = check_shell(box, activate=True, runner=runner)
        require(pin_clean_base(box, "verified", task) == base, "Probe altered repository")
        child = command("commit", "--change", f"ENV PATH={ENV_BIN}:$PATH", box.cid, label)
        require(
            re.fullmatch(r"sha256:[0-9a-f]{64}", child) and child != cfg.image, "No derived image"
        )
    new = replace(cfg, image=child, number=number + 2)
    with Box(replace(new, number=number + 1, seconds=260), dest) as box:
        require(
            check_shell(box, activate=False, runner=runner) == tools,
            "Tool versions differ in agent shell",
        )
        require(
            pin_clean_base(box, "verified", task) == base
            and box.git("rev-parse", "HEAD^{tree}").strip() == tree,
            "Checkout changed",
        )
    private_write(
        dest / "origin.json",
        dict(
            task=task,
            version=VERSION,
            source=digest(record),
            upstream=record["upstream"],
            original=cfg.image,
            prepared=child,
            tag=label,
            tree=tree,
            base=base,
            executables=tools,
        ),
    )
    private_write(dest / "config.json", asdict(new))
    return task


if __name__ == "__main__":
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("dest", type=Path)
    cli.add_argument("number", type=int, help="Reserve four consecutive container numbers")
    args = cli.parse_args()
    print(prepare(args.source, args.dest, args.number))
