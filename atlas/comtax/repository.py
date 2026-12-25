"""Trusted offline repository controller, with a fresh container for every grade.

An issue is eligible only after its unchanged checkout and a reference repair
reproduce the expected opposite outcomes. The controller never downloads images.
It requires an operator-prepared nonroot image pinned by content ID.
"""

import json
import re
from dataclasses import asdict, replace
from pathlib import Path

from .adapters.swe import check_grade, inputs, pro_task
from .checkout import Box, GitWorkspace, apply_clean
from .ledger import check_clean, digest
from .plan import require
from .pro import check_status
from .protocol import lock
from .routing import Incomplete
from .swe_eval import commands, descriptor, parse

LIMIT = 32 * 1024 * 1024
NAME = "comtax.repo-check/1"
PRO_INPUTS = ("test.sh", "test_patch.patch", "run_script.sh", "config.json", "parser.py")


def image_profile(config):
    config.check()
    opts = asdict(config)
    return {k: v for k, v in opts.items() if k not in ("prefix", "number")}


def clean_base(box):
    base = box.git("rev-parse", "HEAD").strip()
    require(
        re.fullmatch("[0-9a-f]{40}", base)
        and not box.git("status", "--porcelain", "--untracked-files=all"),
        "Unclean repository",
    )
    return base


def pin_clean_base(box, setting, task):
    """Verified images can contain an empty setup commit. Only change HEAD on an identical tree."""
    before = clean_base(box)
    if setting == "pro":
        return before
    expected = lock()[task]["base"]
    if before == expected:
        return expected
    require(re.fullmatch("[0-9a-f]{40}", expected), "Invalid registered base")
    tree = box.git("rev-parse", "--verify", before + "^{tree}").strip()
    target = box.git("rev-parse", "--verify", expected + "^{tree}").strip()
    require(
        re.fullmatch("[0-9a-f]{40}", tree) and tree == target,
        "Registered base differs from prepared files",
    )
    box.git("checkout", "--quiet", "--detach", expected)
    require(clean_base(box) == expected, "Could not select registered base")
    box.verified_alignment = dict(image_head=before, task_head=expected, tree=target)
    return expected


def files(root, task):
    pro_task(root / "pro-snapshot", task)
    return root / "pro-snapshot/tasks" / task


def reference(root, setting, task):
    if setting == "pro":
        value = (files(root, task) / "solution/gold_patch.diff").read_bytes().decode()
    else:
        value = descriptor(root, task)[0]["patch"]
        require(digest(value) == lock()[task]["gold"], "Different reference patch")
    require(value.strip(), "Empty reference patch")
    return value


def manifest(root, setting, task, image, base):
    _, _, source = inputs(root, setting, task)
    uid = dict(task=task, source=source, image=image, base=base)
    if setting == "pro":
        cfg = json.loads((files(root, task) / "tests/config.json").read_bytes())
        uid["config"] = digest(cfg)
    else:
        require(base == lock()[task]["base"], "Verified base commit changed")
        uid["setup"] = lock()[task]["setup"]
    return uid


def _write(box, path, text):
    # No user data in shell source. The destination is a constant from PRO_INPUTS.
    require(path in PRO_INPUTS, "Unknown test asset")
    box.checked(["/bin/bash", "-c", 'umask 077; cat > "$1"', "--", "/tests/" + path], data=text)
    require(
        box.checked(["cat", "/tests/" + path], limit=LIMIT) == text,
        "Test input changed during transfer",
    )


def run_pro(root, box, task, details):
    folder = files(root, task) / "tests"
    require(box.cfg.workdir in ("/app", "/testbed"), "Unexpected Pro checkout root")
    detected = box.checked(
        ["/bin/bash", "-c", "if test -d /app; then echo /app; else echo /testbed; fi"]
    )
    require(detected.strip() == box.cfg.workdir, "Pro evaluator would use a different checkout")
    for name in PRO_INPUTS:
        _write(box, name, (folder / name).read_bytes().decode())
    cfg = json.loads((folder / "config.json").read_bytes())
    output = box.call(["/bin/bash", "/tests/test.sh"], deadline=3000, limit=LIMIT)
    details.update(output)
    require(output["status"] in (0, 1), "Verifier process did not finish")
    log = {}
    for key in ("run-script-stdout.txt", "run-script-stderr.txt", "output.json", "reward.txt"):
        log[key] = box.checked(["cat", "/logs/verifier/" + key], limit=LIMIT)
    details["native_logs"] = log
    parsed = json.loads(log["output.json"])
    reward = log["reward.txt"].strip()
    require(reward in ("0", "1"), "Missing Pro verifier score")
    grade = check_status(cfg, parsed)
    require(
        int(reward) == int(grade["pass"]) == 1 - output["status"],
        "Verifier and native status conflict",
    )
    return dict(reward=int(reward), config=cfg, test_report=parsed)


def run_verified(root, box, task, details):
    require(box.cfg.workdir == "/testbed", "Incorrect Verified checkout path")
    script = commands(root, task)
    details["script"] = digest(script)
    output = box.call(
        ["/bin/bash", "--noprofile", "--norc", "-s"],
        data=script,
        deadline=3000,
        limit=LIMIT,
        merged=True,
    )
    details.update(output)
    require(output["status"] == 0, "Evaluator failed outside the tests")
    return dict(parse(root, task, output["stdout"]), test_patch=lock()[task]["test_patch"])


def test_patch(root, box, setting, identity, patch, details, *, control=False):
    """control=True deliberately runs the tests on an unmodified checkout."""
    task = identity["task"]
    require(
        box.verifier and box.cid and box.cfg.image == identity["image"],
        "Fresh evaluator image required",
    )
    require(pin_clean_base(box, setting, task) == identity["base"], "Wrong evaluator base")
    if getattr(box, "verified_alignment", None):
        details["verified_alignment"] = box.verified_alignment
    require(not control or patch == "", "Base check must use an unchanged tree")
    stamp = dict(
        task=task,
        patch=digest(patch),
        base=identity["base"],
        source=identity["source"],
        image=identity["image"],
        fresh=True,
        environment_ok=True,
        evaluator=digest(box.cid),
        completed=False,
        applied=False,
        control=control,
    )
    if not control and not apply_clean(box, identity["base"], patch):
        # A nonempty diff comes from git diff on the exact same image. Failure to
        # apply it indicates a workspace mismatch or transport issue.
        if patch:
            raise Incomplete("Sealed patch did not apply to its clean evaluator")
        return dict(stamp, reward=0, stdout="", stderr="", no_submission=True)
    result = (run_pro if setting == "pro" else run_verified)(root, box, task, details)
    stamp.update(applied=not control, completed=True)
    report = dict(stamp, **details, **result)
    check_clean(report)
    return report


def counts(setting, outcome):
    if setting == "pro":
        d = check_status(outcome["config"], outcome["test_report"])
        f, p = d["fail_to_pass"], d["pass_to_pass"]
        return f["n"], f["passed"], p["n"], p["passed"]
    d = outcome["components"]
    f, p = d["FAIL_TO_PASS"], d["PASS_TO_PASS"]
    return f["n"], f["pass"], p["n"], p["pass"]


def confirm(setting, before, after):
    for r in (before, after):
        require(r["completed"] and r["environment_ok"] and r["fresh"], "Missing control grade")
    require(
        before["control"] and not before["applied"] and not after["control"] and after["applied"],
        "Wrong control patch",
    )
    require(before["evaluator"] != after["evaluator"], "Same checkout used for both controls")
    require(
        all(before[k] == after[k] for k in ["task", "image", "base", "source"]),
        "Control provenance changed",
    )
    n, f, nr, p = counts(setting, before)
    require(
        n > 0 and f == 0 and p == nr and before["reward"] == 0,
        "Expected every target to fail and every regression test to pass on the base",
    )
    require(
        counts(setting, after) == (n, n, nr, nr) and after["reward"] == 1, "Reference patch failed"
    )
    return dict(targets=n, regressions=nr)


def exercise(root, setting, task, config, scratch, record, *, factory=Box):
    root = Path(root)
    profile = image_profile(config)
    gold = reference(root, setting, task)
    reports = []
    for i, patch in enumerate(("", gold)):
        details = {}
        try:
            with factory(replace(config, number=config.number + i), scratch, verifier=True) as box:
                identity = manifest(
                    root, setting, task, config.image, pin_clean_base(box, setting, task)
                )
                report = test_patch(root, box, setting, identity, patch, details, control=i == 0)
                if i:
                    check_grade(setting, task, report, patch, identity)
                reports.append(report)
                record("reference" if i else "unchanged", report)
        except Exception as exc:
            record("error", {"error": type(exc).__name__, "report": details})
            raise
    totals = confirm(setting, *reports)
    return dict(
        schema=NAME,
        setting="verified" if setting != "pro" else "pro",
        identity=identity,
        profile=profile,
        scripted=factory is not Box,
        checks=[digest(r) for r in reports],
        **totals,
    )


def validate(root, setting, task, config, receipt):
    require(
        receipt["schema"] == NAME and receipt["scripted"] is False, "Real image receipt required"
    )
    require(receipt["profile"] == image_profile(config), "Evaluator configuration changed")
    require(
        receipt["setting"] == ("pro" if setting == "pro" else "verified"), "Different evaluator"
    )
    source = receipt["identity"]
    require(
        len(set(receipt["checks"])) == len(receipt["checks"]) == 2
        and all(re.fullmatch("[0-9a-f]{64}", h) for h in receipt["checks"]),
        "Missing independent controls",
    )
    require(
        receipt["targets"] > 0
        and receipt["regressions"] >= 0
        and re.fullmatch("[0-9a-f]{40}", source["base"]),
        "Missing control test evidence",
    )
    require(
        manifest(Path(root), setting, task, config.image, source["base"]) == source,
        "Wrong repository control",
    )
    return dict(source, qualification=digest(receipt))


def replay_receipt(root, setting, task, receipt, base, fixed):
    """An image tag or two digest strings alone cannot qualify a checkout."""
    require(receipt["checks"] == [digest(base), digest(fixed)], "Private test reports changed")
    info = receipt["identity"]
    require(
        all(base[k] == info[k] for k in ("task", "source", "image", "base")),
        "Controls identify a different repository",
    )
    require(
        base["patch"] == digest("") and fixed["patch"] == digest(reference(root, setting, task)),
        "Control patches changed",
    )
    require(
        confirm(setting, base, fixed) == {k: receipt[k] for k in ("targets", "regressions")},
        "Test counts changed",
    )
    for r in (base, fixed):
        if setting == "pro":
            logs = r["native_logs"]
            require(
                digest(r["config"]) == info["config"]
                and json.loads(logs["output.json"]) == r["test_report"]
                and logs["reward.txt"].strip() == str(r["reward"])
                and r["status"] == 1 - r["reward"],
                "Pro logs do not agree",
            )
        else:
            again = parse(root, task, r["stdout"])
            require(
                r["script"] == digest(commands(root, task))
                and r["status"] == 0
                and all(r[k] == v for k, v in again.items()),
                "Verified logs or commands changed",
            )
    check_grade(setting, task, fixed, reference(root, setting, task), info)


def qualified(root, setting, task, config, folder):
    def load(name):
        file = Path(folder) / (name + ".json")
        require(
            not file.is_symlink() and not file.stat().st_mode & 0o077,
            "Require private image reports",
        )
        return json.loads(file.read_bytes())

    receipt = load("qualification")
    info = validate(root, setting, task, config, receipt)
    replay_receipt(Path(root), setting, task, receipt, load("unchanged"), load("reference"))
    return info, receipt


class OfflineEvaluator:
    scripted = False

    def __init__(self, root, config, scratch, receipt):
        self.root = Path(root)
        self.cfg = config
        self.scratch = scratch
        self.receipt = receipt
        self.used = False
        self.partial = {}

    def evaluate(self, setting, task, patch):
        require(not self.used, "Evaluator cannot be reused")
        self.used = True
        identity = validate(self.root, setting, task, self.cfg, self.receipt)
        with Box(self.cfg, self.scratch, verifier=True) as box:
            report = test_patch(self.root, box, setting, identity, patch, self.partial)
            report["qualification"] = identity["qualification"]
            return report


def run_one(log, job, connection, root, config, scratch, folder):
    """One authorized solve on an already qualified image. No model session is opened here."""
    from .dispatch import execute, validate_job

    row = validate_job(job)
    s = row["setting"]
    require(
        s in ("verified", "opening", "dialogue", "pro") and row["method"] == "solver",
        "A coding solver task is required",
    )
    require(job["metadata"].get("image_digest") == config.image, "Unapproved checkout image")
    info, receipt = qualified(root, s, row["task"], config, folder)

    class WorkingCopy(GitWorkspace):
        def seal(self):
            patch = super().seal()
            self.box.close()
            return patch

    with Box(config, scratch) as box:
        require(
            pin_clean_base(box, s, row["task"]) == info["base"],
            "Solver checkout differs from controls",
        )
        workspace = WorkingCopy(box, info)
        evaluator = OfflineEvaluator(
            root, replace(config, number=config.number + 1), scratch, receipt
        )
        return execute(log, job, connection, inputs=root, repository=(workspace, evaluator))
