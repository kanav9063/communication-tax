"""Prepare a new local checkout when the official image pins setuptools at build time.

Opt-in, limited to a one-line dependency pin in a single setup commit. The
original image stays untouched. Neither checkout is qualified for solving here.
"""

import argparse
import json
import os
import re
import subprocess
from dataclasses import asdict, replace
from pathlib import Path

from comtax.checkout import Box, Config
from comtax.ledger import digest
from comtax.plan import require
from comtax.protocol import lock
from comtax.repository import clean_base
from comtax.site import private_write


def pin_only(old, new):
    """Match the entire file. Any second change, including whitespace, rejects this route."""
    plain = 'requires = ["setuptools",'
    pinned = 'requires = ["setuptools==68.0.0",'
    require(
        old.count(plain) == 1 and old.replace(plain, pinned) == new, "Unexpected build-file changes"
    )


def align(box, task):
    before = clean_base(box)
    target = lock()[task]["base"]
    require(
        re.fullmatch(r"[0-9a-f]{40}", target) and before != target,
        "Need registered setup and task commits",
    )
    require(
        box.git("rev-list", "--parents", "-n", "1", before).split() == [before, target],
        "Not a single setup commit",
    )
    require(
        box.git("diff", "--name-status", target, before, "--").strip() == "M\tpyproject.toml",
        "Unexpected edits in setup commit",
    )
    pin_only(
        box.git("show", target + ":pyproject.toml"), box.git("show", before + ":pyproject.toml")
    )
    box.git("checkout", "--quiet", "--detach", target)
    require(clean_base(box) == target, "Checkout is not the registered base")
    return dict(setup=before, base=target, tree=box.git("rev-parse", "HEAD^{tree}").strip())


def command(*args):
    return subprocess.run(
        ["docker", *args],
        check=True,
        capture_output=True,
        timeout=120,
        stdin=subprocess.DEVNULL,
        text=True,
    ).stdout.strip()


def prepare(source, dest, number):
    require(source.is_dir() and not dest.exists(), "Stage in a new directory")
    record = json.loads((source / "origin.json").read_bytes())
    task = record["task"]
    cfg = Config(**json.loads((source / "config.json").read_bytes()))
    cfg.check()
    require(
        record["version"] == "ownership-v1"
        and record["setting"] == "verified"
        and record["workdir"] == cfg.workdir == "/testbed"
        and record["user"] == cfg.user
        and cfg.image in (record["config"], record["prepared"])
        and record["tag"].startswith(cfg.prefix + "-"),
        "Wrong image metadata",
    )
    require(
        command("image", "inspect", "--format", "{{.Id}}", record["tag"]) == cfg.image,
        "Prepared image identity changed",
    )
    dest.mkdir(mode=0o700, parents=True)
    label = f"{cfg.prefix}-base-{number}:local"
    with Box(replace(cfg, number=number, seconds=260), dest) as b:
        proof = align(b, task)
        require(
            not command("image", "ls", "--quiet", "--filter", "reference=" + label),
            "Refusing to replace a local tag",
        )
        child = command("commit", b.cid, label)
        require(
            re.fullmatch(r"sha256:[0-9a-f]{64}", child) and child != cfg.image, "No child image"
        )
    new = replace(cfg, image=child, number=number + 2)
    with Box(replace(new, number=number + 1, seconds=260), dest) as b:
        require(
            clean_base(b) == proof["base"]
            and b.git("rev-parse", "HEAD^{tree}").strip() == proof["tree"],
            "Fresh checkout differs from registered tree",
        )
    private_write(
        dest / "origin.json",
        dict(
            task=task,
            version="setuptools-alignment-v1",
            upstream=record["upstream"],
            source=digest(record),
            original=cfg.image,
            prepared=child,
            tag=label,
            **proof,
        ),
    )
    private_write(dest / "config.json", asdict(new))
    return task


if __name__ == "__main__":
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("dest", type=Path)
    cli.add_argument("number", type=int, help="Reserve this and the next three container indices")
    arg = cli.parse_args()
    print(prepare(arg.source, arg.dest, arg.number))
