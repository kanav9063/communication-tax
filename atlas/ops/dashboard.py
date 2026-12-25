"""Join the immutable study catalog with the separate post-launch evaluation registry."""

import argparse
from pathlib import Path

from comtax.ledger import wire
from comtax.plan import read, require
from comtax.site import catalog
from evaluation import secondary


def build():
    data = catalog()
    data["preferences"] = read("preferences.json")
    later = secondary.catalog()
    require(read("secondary.json") == later, "Regenerate secondary.json and review changed rules")
    require(not set(later) & set(data["diagnostics"]), "Original score collision")
    data["diagnostics"].update(later)
    return data


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("path", type=Path)
    p.parse_args().path.write_bytes(wire(build()) + b"\n")
