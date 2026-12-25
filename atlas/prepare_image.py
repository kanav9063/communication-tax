"""Prepare a private, offline checkout from one local amd64 OCI layout.

The upstream reference is pinned to its manifest hash. No registry login, image
pull, remote tags or code execution. By default only checkout ownership changes. An opt-in compatibility layer
provides the controller sleep path on older Pro base images.
The operator provides an unused local namespace and a new private output folder.
"""

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

from comtax.ledger import wire
from comtax.plan import TASKS, require


def checksum(p):
    with p.open("rb") as f:
        return "sha256:" + hashlib.file_digest(f, "sha256").hexdigest()


def desc(b, media):
    return dict(mediaType=media, digest="sha256:" + hashlib.sha256(b).hexdigest(), size=len(b))


def path(h):
    require(re.fullmatch("sha256:[a-f0-9]{64}", h), "Unknown digest format")
    return "blobs/sha256/" + h[7:]


def safe(p):
    require(p.is_file() and not p.is_symlink(), "Missing local layer")
    return p


def part(root, d):
    p = safe(root / path(d["digest"]))
    require(p.stat().st_size == d["size"] and checksum(p) == d["digest"], "Layout digest mismatch")
    return p


def get(root, d):
    return json.loads(part(root, d).read_bytes())


def ref(root, task, setting):
    if setting == "verified":
        return (
            "docker.io/swebench/sweb.eval.x86_64."
            + task.lower().replace("__", "_1776_")
            + ":latest"
        )
    from comtax.adapters.swe import pro_task

    pro_task(root / "pro-snapshot", task)
    dockerfile = (root / "pro-snapshot/tasks" / task / "environment/Dockerfile").read_text().strip()
    require(
        re.fullmatch(r"FROM ghcr.io/scaleapi/swe-bench_pro-v2:[A-Za-z0-9_.-]+", dockerfile),
        "Unexpected Pro image definition",
    )
    return dockerfile.split()[1]


def names(p):
    # List only. Never extract a member to the host.
    result = subprocess.run(["tar", "-tf", str(p)], capture_output=True, check=True, timeout=420)
    return result.stdout.splitlines()


def reown(p, directory, uid, gid, roots, *, members=None):
    selectors = tuple(x.strip("/").encode() + b"/" for x in roots)
    if members is None:
        members = names(p)
    if not any((x.removeprefix(b"./").rstrip(b"/") + b"/").startswith(selectors) for x in members):
        return None, 0
    out = directory / (p.name + ".tar")
    changed = 0
    with (
        tarfile.open(p, "r:*") as original,
        tarfile.open(out, "w", format=tarfile.PAX_FORMAT) as updated,
    ):
        for t in original:
            require(t.sparse is None, "Do not normalize sparse files")
            name = (t.name.removeprefix("./").rstrip("/") + "/").encode("utf8", "surrogateescape")
            if name.startswith(selectors):
                require(
                    not t.name.startswith("/") and ".." not in Path(t.name).parts,
                    "Unexpected checkout path",
                )
                if t.uid != uid or t.gid != gid:
                    t.uid, t.gid = uid, gid
                    t.uname = t.gname = ""
                    for k in ("uid", "gid", "uname", "gname"):
                        t.pax_headers.pop(k, None)
                    changed += 1
            updated.addfile(t, original.extractfile(t) if t.isfile() else None)
    if not changed:
        out.unlink()
        return None, 0
    return out, changed


def send(archive, name, b):
    info = tarfile.TarInfo(name)
    info.size = len(b)
    archive.addfile(info, io.BytesIO(b))


def archive(tmp, files, cfg, manifest, tag):
    cfg_bytes = wire(cfg)
    manifest["config"] = desc(cfg_bytes, "application/vnd.oci.image.config.v1+json")
    manifest["mediaType"] = "application/vnd.oci.image.manifest.v1+json"
    mb = wire(manifest)
    md = desc(mb, manifest["mediaType"])
    md["annotations"] = {
        "org.opencontainers.image.ref.name": tag,
        "io.containerd.image.name": "docker.io/library/" + tag,
    }
    md["platform"] = dict(architecture="amd64", os="linux")
    index = wire(
        dict(schemaVersion=2, mediaType="application/vnd.oci.image.index.v1+json", manifests=[md])
    )
    out = tmp / "prepared.tar"
    with tarfile.open(out, "w", format=tarfile.USTAR_FORMAT) as f:
        send(f, "oci-layout", wire(dict(imageLayoutVersion="1.0.0")))
        send(f, "index.json", index)
        send(f, path(md["digest"]), mb)
        send(f, path(manifest["config"]["digest"]), cfg_bytes)
        for h, source in files.items():
            info = tarfile.TarInfo(path(h))
            info.size = source.stat().st_size
            with source.open("rb") as data:
                f.addfile(info, data)
    return out, manifest["config"]["digest"], md["digest"]


def sleep_link(tmp, matched):
    """Do not replace an existing file or touch the benchmark checkout."""
    require(matched == {b"bin/sleep", b"usr/bin/timeout"}, "Unexpected executable paths")
    filename = tmp / "sleep-alias.tar"
    info = tarfile.TarInfo("usr/bin/sleep")
    info.type = tarfile.SYMTYPE
    info.linkname = "/bin/sleep"
    info.mode = 0o777
    with tarfile.open(filename, "x", format=tarfile.USTAR_FORMAT) as archive_file:
        archive_file.addfile(info)
    return filename


def prepare(a):
    link = getattr(a, "pro_sleep_link", False)
    require(not link or a.setting == "pro", "Sleep alias restricted to Pro")
    version = "ownership-pro-sleep-v1" if link else "ownership-v1"
    require(a.task in TASKS[a.setting], "Only pinned issues")
    require(re.fullmatch("codex-[a-z0-9-]{5,58}", a.tag), "Private image name required")
    require(re.fullmatch("[1-9][0-9]{0,7}:[1-9][0-9]{0,7}", a.user), "Nonroot UID and GID")
    require(1 <= a.number < 10**9 and 1 <= a.memory <= 8, "Invalid verifier resources")
    uid, gid = map(int, a.user.split(":"))
    reference = ref(a.root, a.task, a.setting)
    index = json.loads(safe(a.layout / "index.json").read_bytes())
    primary = [m for m in index["manifests"] if m["digest"] == a.digest]
    require(len(primary) == 1, "OCI layout does not contain this immutable manifest")
    source = get(a.layout, primary[0])
    cfg = get(a.layout, source["config"])
    require(cfg["architecture"] == "amd64" and cfg["os"] == "linux", "Worker platform mismatch")
    config = cfg["config"]
    require(not config.get("Volumes"), "Image requires persistent storage")
    workdir = a.workdir or config.get("WorkingDir", "").rstrip("/")
    require(
        workdir in ("/app", "/testbed") and (a.setting == "pro" or workdir == "/testbed"),
        "Unknown workdir",
    )
    layers = source["layers"]
    require(len(layers) == len(cfg["rootfs"]["diff_ids"]), "Incomplete layer map")
    label = a.tag + ":local"
    # Drop startup hooks. The benchmark controller selects the executable and arguments.
    for key in ("Entrypoint", "OnBuild", "Healthcheck", "Cmd", "Shell"):
        config.pop(key, None)
    config.update(User=a.user, WorkingDir=workdir, Cmd=["/usr/bin/sleep", "1"])
    config["Labels"] = {
        "org.comtax.prepared": a.tag,
        "org.comtax.source": a.digest,
        "org.comtax.version": version,
    }
    a.out.mkdir(mode=0o700, exist_ok=False, parents=True)
    with TemporaryDirectory(dir=a.out) as folder:
        tmp = Path(folder)
        require(
            shutil.disk_usage(tmp).free > (500 + 20) * 1024**3, "Maintain the required disk reserve"
        )
        matched = set()
        files = {}
        changes = []
        for i, d in enumerate(layers):
            p = part(a.layout, d)
            members = names(p)
            if link:
                paths = {
                    b"bin/sleep",
                    b"usr/bin/timeout",
                    b"usr/bin/sleep",
                    b"bin/.wh.sleep",
                    b"usr/bin/.wh.sleep",
                }
                matched.update(
                    x.removeprefix(b"./").rstrip(b"/")
                    for x in members
                    if x.removeprefix(b"./").rstrip(b"/") in paths
                )
            prepared, n = reown(p, tmp, uid, gid, [workdir], members=members)
            if prepared:
                h = checksum(prepared)
                layers[i] = dict(
                    digest=h,
                    size=prepared.stat().st_size,
                    mediaType="application/vnd.oci.image.layer.v1.tar",
                )
                cfg["rootfs"]["diff_ids"][i] = h
                changes.append(dict(index=i, ownership=n, digest=h))
                files[h] = prepared
            else:
                require(
                    d["mediaType"].endswith(("tar+gzip", "tar.gzip", "layer.v1.tar")),
                    "Unexpected layer encoding",
                )
                media = "application/vnd.oci.image.layer.v1.tar" + (
                    "" if d["mediaType"].endswith(".tar") else "+gzip"
                )
                layers[i] = dict(digest=d["digest"], size=d["size"], mediaType=media)
                files[d["digest"]] = p
        if link:
            extra = sleep_link(tmp, matched)
            h = checksum(extra)
            files[h] = extra
            changes.append(
                dict(index=len(layers), alias="/usr/bin/sleep", source="/bin/sleep", digest=h)
            )
            layers.append(
                dict(
                    digest=h,
                    size=extra.stat().st_size,
                    mediaType="application/vnd.oci.image.layer.v1.tar",
                )
            )
            cfg["rootfs"]["diff_ids"].append(h)
            if "history" in cfg:
                cfg["history"].append(
                    dict(created_by="ComTax: provide sleep path for the offline container lifetime")
                )
        output, config_hash, prepared_hash = archive(tmp, files, cfg, source, label)
        receipt = dict(
            setting=a.setting,
            task=a.task,
            reference=reference,
            upstream=a.digest,
            user=a.user,
            workdir=workdir,
            changed=changes,
            tag=label,
            config=config_hash,
            prepared=prepared_hash,
            version=version,
        )
        (a.out / "origin.json").write_bytes(wire(receipt))
        if not a.install:
            output.replace(a.out / "prepared.tar")
            return receipt
        print("Installing isolated image", a.tag, flush=True)
        # Never replace an existing local name.
        existing = subprocess.run(
            ["docker", "image", "ls", "--quiet", "--filter", "reference=" + label],
            capture_output=True,
            check=True,
            timeout=20,
        )
        require(not existing.stdout.strip(), "Private tag in use")
        subprocess.run(
            ["docker", "image", "load", "-q", "-i", str(output)],
            capture_output=True,
            check=True,
            timeout=600,
        )
        out = (
            subprocess.run(
                [
                    "docker",
                    "image",
                    "inspect",
                    label,
                    "--format",
                    '{{.Id}} {{index .Config.Labels "org.comtax.prepared"}} {{.Config.User}}',
                ],
                capture_output=True,
                check=True,
                timeout=20,
            )
            .stdout.decode()
            .strip()
            .split()
        )
        require(
            out[1:] == [a.tag, a.user] and out[0] in {config_hash, prepared_hash},
            "Loaded image identity mismatch",
        )
        record = dict(
            image=out[0],
            prefix=a.prefix,
            number=a.number,
            workdir=workdir,
            user=a.user,
            cpus=1,
            memory=a.memory,
            seconds=3000,
        )
        (a.out / "config.json").write_bytes(wire(record))
        return dict(receipt, image=out[0])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("setting", choices=["verified", "pro"])
    p.add_argument("task")
    p.add_argument("layout", type=Path)
    p.add_argument("digest")
    p.add_argument("out", type=Path)
    p.add_argument("--tag", required=True)
    p.add_argument("--prefix", required=True)
    p.add_argument("--number", type=int, required=True)
    p.add_argument("--user", default="1000:1000")
    p.add_argument("--workdir")
    p.add_argument("--memory", type=int, default=4)
    p.add_argument("--install", action="store_true")
    p.add_argument(
        "--pro-sleep-link",
        action="store_true",
        help="Only after an offline probe verifies /bin/sleep exists and /usr/bin/sleep is missing.",
    )
    opts = p.parse_args()
    os.umask(0o077)
    info = prepare(opts)
    print("Verified", info["task"], "changed layers", len(info["changed"]))
