"""Measure one offline verification process within an isolated Linux container."""

import json
import platform
import resource
import runpy
import sys
import time
from pathlib import Path


def number(file):
    path = Path("/sys/fs/cgroup") / file
    if path.exists():
        raw = path.read_text().strip()
        if raw.isdigit():
            return int(raw)
    return None


if __name__ == "__main__":
    out = Path(sys.argv[1])
    sys.argv = sys.argv[2:]
    script = Path(sys.argv[0])
    if script.parent != Path(".") or not script.name.startswith("verify_"):
        raise ValueError("Unsupported script")
    start = time.monotonic()
    ok = False
    try:
        runpy.run_path(str(script), run_name="__main__")
        ok = True
    finally:
        usage = resource.getrusage(resource.RUSAGE_SELF)
        stats = {
            "script": script.name,
            "wall_s": round(time.monotonic() - start, 3),
            "cpu_s": round(usage.ru_utime + usage.ru_stime, 3),
            "rss_kib": usage.ru_maxrss,
            "cgroup_peak": number("memory.peak"),
            "cgroup_max": number("memory.max"),
            "python": platform.python_version(),
            "ok": ok,
        }
        out.write_text(json.dumps(stats, sort_keys=True, indent=2) + "\n")
