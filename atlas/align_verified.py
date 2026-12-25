"""Restore a registered base after a verified build-only setup commit.

Allow only the reviewed build and permission changes listed here.
The official image is untouched. Recheck the derived image against both controls.
"""

import argparse
import hashlib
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

# Full-index hashes of build-time edits in the five public Sphinx images.
# Their sole parent is the registered base. All five add pytest -rA to tox.ini.
# Four also limit build dependencies in setup.py. Keep the installed packages
# and restore the exact tracked files before running either set of controls.
SPHINX_PATCHES = {
    "sphinx-doc__sphinx-11510": "d3ab7ba660d60981f3ce84fbc652c519dd086b1b61c4ce4511ab2340c80cf821",
    "sphinx-doc__sphinx-7590": "20dbaa76c6fc381460c8c0f367fa6dbe59f8b7d36fa9cca3549b6ab9922f2984",
    "sphinx-doc__sphinx-8548": "f5cd1302f79793f6e99e80b86ed876d4eb775340ac70ed83b3f7ada3d003aeec",
    "sphinx-doc__sphinx-9229": "a64e56ed2a0ef394e284f7619c48bffb9430d3757f07eee7efa8623e2f59c46c",
    "sphinx-doc__sphinx-9461": "6d80c29ec1ef3ca70df80381cccb0830f33605ee911b26ea57ce17bdccc43d80",
}


MODE_ONLY = {
    "django__django-12708": (
        6200,
        "4940de367eccc877a55a0071528e9ac27e61a149b43220b7f4ac3bf3ed69233f",
    ),
    "sympy__sympy-17630": (
        1636,
        "aa3e7d7ab2c07474b514df4c2f8a48ca64c8b9581221cb96114e37b74f40e8c1",
    ),
}


def verify_permissions(raw, expected):
    count, locked = expected
    entries = raw.splitlines()
    require(
        len(entries) == count and hashlib.sha256(raw.encode()).hexdigest() == locked,
        "Unreviewed mode change",
    )
    for item in entries:
        fields = item.split("\t", 1)[0].split()
        require(
            len(fields) == 5
            and fields[:2] == [":100644", "100755"]
            and fields[4] == "M"
            and fields[2] == fields[3]
            and re.fullmatch(r"[a-f0-9]{40}", fields[2]),
            "Expected executable bits only",
        )


def check_build_change(box, task, target, before):
    if task in MODE_ONLY:
        raw = box.git(
            "diff",
            "--no-color",
            "--no-ext-diff",
            "--no-textconv",
            "--raw",
            "--no-abbrev",
            target,
            before,
            "--",
        )
        verify_permissions(raw, MODE_ONLY[task])
        return "mode-alignment-v1"
    paths = box.git("diff", "--name-status", target, before, "--").splitlines()
    if task in SPHINX_PATCHES:
        require(
            paths in (["M\ttox.ini"], ["M\tsetup.py", "M\ttox.ini"]),
            "Unexpected Sphinx build files",
        )
        change = box.git(
            "diff",
            "--no-color",
            "--no-ext-diff",
            "--no-textconv",
            "--full-index",
            target,
            before,
            "--",
        )
        require(
            hashlib.sha256(change.encode()).hexdigest() == SPHINX_PATCHES[task],
            "Unreviewed Sphinx setup diff",
        )
        return "sphinx-setup-alignment-v1"
    require(paths == ["M\tpyproject.toml"], "Unexpected edits in setup commit")
    pin_only(
        box.git("show", target + ":pyproject.toml"), box.git("show", before + ":pyproject.toml")
    )
    return "setuptools-alignment-v1"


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
    version = check_build_change(box, task, target, before)
    box.git("checkout", "--quiet", "--detach", target)
    require(clean_base(box) == target, "Checkout is not the registered base")
    return dict(
        version=version, setup=before, base=target, tree=box.git("rev-parse", "HEAD^{tree}").strip()
    )


def report_options(box, proof):
    """Keep the upstream Sphinx pytest result listing after restoring tox.ini.

    Only the output detail changes. Tests, selectors, Python environment, parser,
    policy for missing test reports and native pass criteria remain unchanged.
    """
    if proof["version"] != "sphinx-setup-alignment-v1":
        return []
    prior = box.checked(
        ["/bin/bash", "--noprofile", "--norc", "-c", 'printf "%s" "${PYTEST_ADDOPTS:-}"']
    )
    require(prior == "", "Existing pytest options")
    proof["reporting"] = {"PYTEST_ADDOPTS": "-rA"}
    return ["--change", "ENV PYTEST_ADDOPTS=-rA"]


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
        options = report_options(b, proof)
        child = command("commit", *options, b.cid, label)
        require(
            re.fullmatch(r"sha256:[0-9a-f]{64}", child) and child != cfg.image, "No child image"
        )
    new = replace(cfg, image=child, number=number + 2)
    with Box(replace(new, number=number + 1, seconds=260), dest) as b:
        if "reporting" in proof:
            require(
                b.checked(["/usr/bin/printenv", "PYTEST_ADDOPTS"]).strip() == "-rA",
                "Sphinx result listing missing",
            )
        require(
            clean_base(b) == proof["base"]
            and b.git("rev-parse", "HEAD^{tree}").strip() == proof["tree"],
            "Fresh checkout differs from registered tree",
        )
    private_write(
        dest / "origin.json",
        dict(
            task=task,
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
