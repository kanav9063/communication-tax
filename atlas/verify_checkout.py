"""Local fixture only. Two or more fresh, offline containers, using a locally built test image.
No real SWE task, remote registry, payment, credentials or submission.
"""

import argparse
import json
import os
from collections import Counter
from pathlib import Path

from comtax.checkout import Box, Config, GitWorkspace, apply_clean
from comtax.ledger import digest
from comtax.plan import require

START = """import os, pathlib,subprocess
p=pathlib.Path('/tmp/demo')
p.mkdir()
os.chdir(p)
(p/"cart.py").write_text("def quantity(items):\\n    return len(items)\\n")
g=lambda *a:subprocess.run(['/usr/bin/git','-c','user.email=fixture@example.invalid','-c','user.name=fixture',*a],check=True)
os.environ.update(GIT_AUTHOR_DATE='2026-12-01T00:00:00+00:00',GIT_COMMITTER_DATE='2026-12-01T00:00:00+00:00')
g("init","--template=","--quiet")
g("add","cart.py")
g("commit","--quiet","-m","cart")
"""
CHANGE = """python3 -B - <<'PY'
from pathlib import Path
Path('cart.py').write_text("def quantity(items):\\n    return sum(items.values())\\n")
Path('notes.txt').write_text("Track units, including repeated items.\\n")
PY
"""
TEST = (
    "from cart import quantity\nassert quantity({'pear':1,'apple':2})==3\nassert quantity({})==0\n"
)


def prepare(box):
    box.checked(["/usr/bin/python3", "-B", "-"], data=START, cwd="/tmp")
    return box.git("rev-parse", "HEAD").strip()


def judge(box):
    return box.call(["/usr/bin/python3", "-B", "-"], data=TEST)["status"] == 0


def exercise(image, prefix, start, scratch, extended):
    uid = f"{os.getuid()}:{os.getgid()}"
    jobs = []

    def new():
        cfg = Config(image, prefix, start + len(jobs), "/tmp/demo", uid, seconds=120)
        b = Box(cfg, scratch, fixture=True, verifier=bool(jobs))
        jobs.append(b)
        return b

    with new() as source:
        base = prepare(source)
        ws = GitWorkspace(source, dict(task="fixture", base=base, image=image))
        source.checked(
            [
                "/usr/bin/python3",
                "-B",
                "-c",
                "from pathlib import Path;assert not any(Path(p).exists() for p in ['/tests','/logs/verifier'])",
            ]
        )
        require(
            ws.apply("run_shell", dict(command="cat cart.py"))["status"] == 0,
            "Cannot inspect work tree",
        )
        before = ws.observe_checkout()
        require(
            before["available"] and not before["tracked_dirty"] and not before["untracked"],
            "Dirty checkout",
        )
        require(ws.apply("run_shell", dict(command=CHANGE))["status"] == 0, "Cannot edit")
        after = ws.observe_checkout()
        require(
            after["available"]
            and after["tracked_dirty"]
            and after["untracked"] == 1
            and before["tracked"] != after["tracked"],
            "Edit was not observed",
        )
        require(
            ws.apply(
                "run_shell",
                dict(command="python3 -B -c 'from cart import quantity;assert quantity({})==0'"),
            )["status"]
            == 0,
            "Cannot test",
        )
        if extended:
            answer = ws.apply("run_shell", dict(command="python3 -B -c 'print(24001*chr(120))'"))
            require(
                answer.get("truncated")
                and len(answer["stdout"]) == 24000
                and len(ws.extras) == 1
                and len(json.loads(ws.extras[0])["stdout"]) == 24002,
                "Missing full output",
            )
        patch = ws.seal()
        require(patch.count("diff --git") == 2 and "notes.txt" in patch, "Untracked addition lost")
        for fn in (ws.seal, lambda: ws.apply("run_shell", {"command": "true"})):
            try:
                fn()
            except ValueError:
                continue
            raise AssertionError("Sealed checkout reopened")
        source_id = source.cid
    stats = Counter(clean_checkouts=1, workspaces=1)
    for kind in ["repair", "empty", "broken", "wrong"] if extended else ["repair"]:
        with new() as target:
            require(target.cid != source_id and prepare(target) == base, "Not fresh")
            target.checked(
                [
                    "/usr/bin/python3",
                    "-B",
                    "-c",
                    "from pathlib import Path\nfor d in ['/tests','/logs/verifier']:\n p=Path(d)/'marker'\n assert not p.exists()\n p.write_text('only in this evaluator')\n assert p.read_text()=='only in this evaluator'",
                ]
            )
            stats["clean_verifier_directories"] += 1
            stats["clean_checkouts"] += 1
            require(not judge(target), "No-op looks solved")
            stats["base_failed"] += 1
            content = {
                "empty": "",
                "broken": "not a patch",
                "repair": patch,
                "wrong": patch.replace("sum(items.values())", "sum(items.values())-1"),
            }[kind]
            accepted = apply_clean(target, base, content)
            require(accepted == (kind in ["repair", "wrong"]), "Patch application mismatch")
            require(judge(target) == (kind == "repair"), "Wrong patch grade")
            stats[kind] += 1
    return dict(
        counts=dict(stats),
        network="none",
        image=image,
        checkout=base,
        patch=digest(patch),
        independent=all(j.cid is None for j in jobs),
        provider_calls=0,
        real_issues=0,
        scope="Toy cart repository and real git diff. Separate disposable grading containers.",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("image")
    p.add_argument("prefix")
    p.add_argument("start", type=int)
    p.add_argument("scratch", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--extended", action="store_true")
    args = p.parse_args()
    out = args.out
    del args.out
    data = exercise(**vars(args))
    print(data["counts"])
    with out.open("x") as f:
        f.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
