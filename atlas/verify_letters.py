"""Generate a portable, numeric lookup for the two orthographic diagnostics.

The reference is the behavior of CPython 3.12's isalpha and Unicode name
predicates. The catalog contains only the integer boundaries at which the
two predicates change. No third-party text or user responses are needed.
"""

import argparse
import hashlib
import json
import unicodedata
from collections import Counter
from pathlib import Path

from comtax.plan import require


def native(ch):
    if not ch.isalpha():
        return 0
    name = unicodedata.name(ch, "")
    return 1 if name.startswith("DEVANAGARI") else 2 if name.startswith("LATIN") else 3


def build():
    require(unicodedata.unidata_version == "15.0.0", "Use the designated CPython 3.12 runtime")
    runs = []
    payload = bytearray()
    for n in range(0x110000):
        code = native(chr(n))
        if not n or payload[-1] != code:
            runs.append([n, code])
        payload.append(code)
    return dict(
        unicode="15.0.0",
        labels=[None, "devanagari", "latin", "other"],
        ranges=runs,
        lookup_sha256=hashlib.sha256(payload).hexdigest(),
    )


def verify():
    from comtax.letters import REF, label

    differences = Counter()
    classes = Counter()
    names = REF["labels"]
    table = bytearray()
    native_table = bytearray()
    for n in range(0x110000):
        c = chr(n)
        observed = names.index(label(c))
        target = native(c)
        classes[str(observed)] += 1
        table.append(observed)
        native_table.append(target)
        if observed != target:
            differences[str(target) + "->" + str(observed)] += 1
    locked = hashlib.sha256(table).hexdigest()
    require(locked == REF["lookup_sha256"], "Classifier has changed")
    if unicodedata.unidata_version == REF["unicode"]:
        require(not differences, "Runtime and reference disagree")
    return dict(
        local=unicodedata.unidata_version,
        reference=REF["unicode"],
        class_counts=classes,
        locked=locked,
        native=hashlib.sha256(native_table).hexdigest(),
        differences=differences,
        different=sum(differences.values()),
        codepoints=len(table),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("--build", action="store_true")
    a = p.parse_args()
    result = build() if a.build else verify()
    with a.out.open("x") as f:
        json.dump(result, f, sort_keys=True, separators=(",", ":"))
        f.write("\n")
    print(result["lookup_sha256"] if a.build else result)
