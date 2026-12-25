"""Offline, disposable coding workspace. The host controller has no model credentials.

The model sees only one shell inside a short-lived checkout container. The
controller never executes model content on the host. Every evaluator must open
a separate container from the same registered image. No Docker socket, project
tree, grader files, home or credentials are mounted in the checkout.

This module does not pull, build or approve images. Supply a locally built study
image with a prepared, writable checkout and a nonroot user. Smoke tests instead
use a tiny read-only fixture image with a disposable checkout in /tmp.
"""

import json
import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import PurePosixPath

from .ledger import check_clean, digest
from .plan import require
from .routing import Incomplete

SHELL = dict(
    name="run_shell",
    description="Run a shell command in the offline repository. Each command starts at the repository root. Changes persist. Time limit 90 s. Output shown up to 24,000 characters.",
    parameters=dict(
        type="object", required=["command"], properties={"command": {"type": "string"}}
    ),
)


@dataclass(frozen=True)
class Config:
    image: str
    prefix: str
    number: int
    workdir: str
    user: str
    cpus: int = 1
    memory: int = 2
    seconds: int = 300

    # The controller always requires an explicit task-specific scratch directory.
    def check(self):
        require(re.fullmatch(r"sha256:[0-9a-f]{64}", self.image), "Use an immutable local image ID")
        require(re.fullmatch(r"codex-[a-z][a-z0-9-]{2,48}", self.prefix), "Task name required")
        require(type(self.number) is int and 1 <= self.number <= 10**9, "Invalid container index")
        require(
            re.fullmatch(r"[1-9][0-9]{0,8}:[1-9][0-9]{0,8}", self.user), "Nonroot UID:GID required"
        )
        require(
            re.fullmatch(r"/[a-zA-Z0-9_./-]{1,100}", self.workdir)
            and ".." not in PurePosixPath(self.workdir).parts
            and self.workdir == str(PurePosixPath(self.workdir)),
            "Invalid repository directory",
        )
        for n, cap in [(self.cpus, 2), (self.memory, 8), (self.seconds, 3600)]:
            require(type(n) is int and 1 <= n <= cap, "Fixture resources outside limits")


class Box:
    def __init__(self, config, scratch, *, fixture=False, verifier=False):
        config.check()
        self.cfg = config
        self.scratch = scratch
        self.fixture = fixture
        self.verifier = verifier
        self.cid = None
        self.started = None

    def args(self):
        c = self.cfg
        flags = ["--read-only"] if self.fixture else []
        if self.verifier:
            uid, gid = c.user.split(":")
            for dest, size in [("/tests", 64), ("/logs/verifier", 128)]:
                flags.extend(
                    ["--tmpfs", f"{dest}:rw,noexec,nosuid,nodev,uid={uid},gid={gid},size={size}m"]
                )
        return [
            "docker",
            "run",
            "--pull",
            "never",
            "--rm",
            "--detach",
            "--network",
            "none",
            "--name",
            f"{c.prefix}-{c.number}",
            "--cpus",
            str(c.cpus),
            "--memory",
            f"{c.memory}g",
            "--memory-swap",
            f"{c.memory}g",
            "--pids-limit",
            "256",
            "--user",
            c.user,
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--tmpfs",
            f"/tmp:rw,exec,nosuid,nodev,size={min(4096, c.memory * 512)}m",
            # Docker quotas do not change host CPU discovery for older Go versions.
            # Keep compiler workers under the CPU and process limits.
            "--env",
            f"GOMAXPROCS={c.cpus}",
            "--log-driver",
            "none",
            "--env",
            "HOME=/tmp",
            "--env",
            "GIT_TERMINAL_PROMPT=0",
            *flags,
            "--entrypoint",
            "/usr/bin/sleep",
            c.image,
            str(c.seconds),
        ]

    def __enter__(self):
        require(self.started is None, "Containers cannot be reused")
        self.started = time.monotonic()
        p = subprocess.run(self.args(), capture_output=True, stdin=subprocess.DEVNULL, timeout=45)
        if p.returncode != 0:
            raise Incomplete("Unable to start the assigned offline workspace")
        cid = p.stdout.decode("ascii").strip()
        require(re.fullmatch("[0-9a-f]{64}", cid), "Missing container identity")
        self.cid = cid
        try:
            fmt = "{{.HostConfig.NetworkMode}} {{.Config.User}} {{.Image}} {{len .HostConfig.Binds}} {{.HostConfig.Privileged}}"
            result = subprocess.run(
                ["docker", "inspect", "--type", "container", "--format", fmt, cid],
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=10,
                check=True,
            )
            require(
                result.stdout.decode().split()
                == ["none", self.cfg.user, self.cfg.image, "0", "false"],
                "Container does not match the reservation",
            )
        except BaseException:
            self.close()
            raise
        return self

    def close(self):
        if self.cid:
            cid, self.cid = self.cid, None
            p = subprocess.run(
                ["docker", "stop", "--time", "1", cid],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=15,
            )
            if p.returncode and b"No such container" not in p.stderr:
                raise Incomplete("Workspace cleanup failed")

    def __exit__(self, *args):
        self.close()

    def call(self, argv, *, data="", cwd=None, deadline=90, limit=8 * 1024 * 1024, merged=False):
        require(self.cid is not None, "No running workspace")
        require(
            type(deadline) is int and 1 <= deadline <= self.cfg.seconds, "Invalid command timeout"
        )
        require(
            type(data) is str and len(data.encode()) <= limit, "Input exceeds the protocol budget"
        )
        require(
            type(argv) is list and all(type(x) is str for x in argv) and argv, "Bad argument list"
        )
        budget = int(self.cfg.seconds - (time.monotonic() - self.started)) - 2
        if budget <= 0:
            raise Incomplete("Workspace time exhausted")
        seconds = min(deadline, budget)
        args = [
            "docker",
            "exec",
            "-i",
            "-w",
            cwd or self.cfg.workdir,
            self.cid,
            "/usr/bin/timeout",
            "-k",
            "2",
            str(seconds),
            *argv,
        ]
        # Use unlinked private files to avoid a pipe deadlock and bound resident memory.
        with (
            tempfile.TemporaryFile(dir=self.scratch) as inp,
            tempfile.TemporaryFile(dir=self.scratch) as out,
            tempfile.TemporaryFile(dir=self.scratch) as err,
        ):
            inp.write(data.encode())
            inp.seek(0)
            with subprocess.Popen(
                args, stdin=inp, stdout=out, stderr=subprocess.STDOUT if merged else err
            ) as p:
                end = time.monotonic() + seconds + 6
                try:
                    while p.poll() is None:
                        if time.monotonic() > end:
                            raise Incomplete("Checkout runner timed out")
                        if os.fstat(out.fileno()).st_size + os.fstat(err.fileno()).st_size > limit:
                            raise Incomplete("Command output exceeded recording limit")
                        time.sleep(0.025)
                except BaseException:
                    p.kill()
                    p.wait()
                    self.close()
                    raise
                status = p.returncode
            out.seek(0)
            err.seek(0)
            stdout, stderr = out.read(limit + 1), err.read(limit + 1)
            require(len(stdout) + len(stderr) <= limit, "Output exceeds the recording limit")
        if status in (124, 125, 126, 127, 137) and (
            "timeout" in argv[0] or status in (124, 137) or b"Error response from daemon" in stderr
        ):
            raise Incomplete("Workspace command did not finish")
        stream = stdout if merged else stderr
        if status and (
            b"Error response from daemon" in stream or b"OCI runtime exec failed" in stream
        ):
            raise Incomplete("Workspace disconnected")
        result = dict(status=status, stdout=stdout.decode("utf8"), stderr=stderr.decode("utf8"))
        check_clean(result)
        return result

    def checked(self, argv, **opts):
        r = self.call(argv, **opts)
        if r["status"] != 0:
            raise Incomplete("Checkout setup or sealing command failed")
        return r["stdout"]

    def git(self, *args, data=""):
        return self.checked(
            [
                "/usr/bin/git",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "core.fsmonitor=false",
                "--no-pager",
                *args,
            ],
            data=data,
        )


class GitWorkspace:
    """Wrap a clean prepared checkout. Never use a model-supplied command as the grade."""

    def __init__(self, box, identity):
        self.box = box
        self.scripted = box.fixture
        self.base = identity["base"]
        require(re.fullmatch("[0-9a-f]{40}", self.base), "Invalid pinned revision")
        require(identity["image"] == box.cfg.image and box.cid, "Image drift")
        require(box.git("rev-parse", "HEAD").strip() == self.base, "Repository base mismatch")
        require(not box.git("status", "--porcelain", "--untracked-files=all"), "Dirty initial tree")
        self.info = dict(identity, offline=True, clean=True, workspace=digest(box.cid))
        self.closed = False
        self.extras = []

    def identity(self):
        return dict(self.info)

    def tools(self):
        return [SHELL]

    def observe_checkout(self):
        """Fingerprint tracked changes without staging files or writing to the index.

        Untracked paths are counted separately. They preclude the strong claim
        that a test was run on the final tracked version of the entire patch.
        """
        try:
            patch = self.box.git(
                "--no-optional-locks",
                "diff",
                "--binary",
                "--no-color",
                "--no-ext-diff",
                "--no-textconv",
                self.base,
                "--",
                ".",
            )
            more = self.box.git(
                "--no-optional-locks", "ls-files", "--others", "--exclude-standard", "-z", "--", "."
            )
        except (Incomplete, UnicodeError, subprocess.TimeoutExpired) as exc:
            return dict(available=False, error=type(exc).__name__)
        return dict(
            available=True,
            tracked=digest(patch),
            tracked_dirty=bool(patch),
            new_paths=digest(more),
            untracked=more.count("\0"),
        )

    def apply(self, name, args):
        require(not self.closed, "Workspace already sealed")
        if (
            name != "run_shell"
            or type(args) is not dict
            or set(args) != {"command"}
            or type(args["command"]) is not str
            or not args["command"].strip()
            or len(args["command"].encode()) > 65536
        ):
            return "Error: supply one nonempty command under 65536 bytes."
        result = self.box.call(
            ["/bin/bash", "--noprofile", "--norc", "-s"], data=args["command"] + "\n"
        )
        if len(result["stdout"]) + len(result["stderr"]) > 24000:
            self.extras.append(json.dumps(result, ensure_ascii=False, sort_keys=True))
            visible = 24000
            result = dict(result)
            for field in ("stderr", "stdout"):
                result[field] = result[field][:visible]
                visible -= len(result[field])
            result["truncated"] = True
        return result

    def seal(self):
        require(not self.closed, "Duplicate submission")
        self.closed = True
        # Include untracked files and any commits made by the solver. Compare to the original base.
        self.box.git("add", "--all", "--", ".")
        return self.box.git(
            "diff",
            "--cached",
            "--binary",
            "--no-color",
            "--no-ext-diff",
            "--no-textconv",
            self.base,
            "--",
            ".",
        )


def apply_clean(box, base, patch):
    require(
        box.git("rev-parse", "HEAD").strip() == base and not box.git("status", "--porcelain"),
        "Evaluator must start with a clean original checkout",
    )
    if not patch:
        return False
    return (
        box.call(
            [
                "/usr/bin/git",
                "-c",
                "core.hooksPath=/dev/null",
                "apply",
                "--binary",
                "--whitespace=nowarn",
                "-",
            ],
            data=patch,
        )["status"]
        == 0
    )
