"""Keep a locally licensed instruction separate from the public experiment code.
The prompt hashes in the study always refer to the original, including in a preview.
"""

import json
import os
from pathlib import Path

from .ledger import digest

STYLE = json.loads((Path(__file__).resolve().parents[1] / "catalog/style-lock.json").read_bytes())
MARKER = STYLE["marker"]


def apply(arms, source):
    if not source:
        return
    text = Path(source).read_text()
    if digest(text) != STYLE["hash"] or len(text) != STYLE["length"]:
        raise ValueError("Supplied private instruction differs from the registered version")
    for key in STYLE["variants"]:
        k = "instruction" if key == "simple-skill" else "editor_prompt"
        if arms[key][k].count(MARKER) != 1:
            raise ValueError("Expected private style placeholder")
        arms[key][k] = arms[key][k].replace(MARKER, text)


def placeholder(p):
    return any(MARKER in (p.get(k) or "") for k in ("instruction", "editor_prompt"))


def expected(p, s):
    key = p["id"]
    if key not in STYLE["variants"]:
        return digest(p)
    pinned = STYLE["variants"][key]["published" if s in ("published", "bank", "revised") else "sql"]
    if not placeholder(p) and digest(p) != pinned:
        raise ValueError("Private style route changed")
    return pinned


def length(text):
    value = text or ""
    return len(value) + value.count(MARKER) * (STYLE["length"] - len(MARKER))


def load(arms):
    apply(arms, os.environ.get("COMTAX_STYLE_FILE"))
