"""Optional owner-only transcript views. Read the raw sources only on the worker.
The public catalog contains digests and counts. All strings stay in a separate private directory.
"""

import argparse
import gzip
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from comtax.ledger import check_clean, digest, wire
from comtax.plan import ROOT, read, require
from comtax.routing import plan_hash
from comtax.site import private_write

SENSITIVE = re.compile(
    r"(?:https?://|www\.)\S+|[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}|"
    r"(?<!\w)(?:\+?[\d(). -])?(?:\(?\d{3}\)?[ .-]?)?\d{3}[ .-]?\d{4}(?!\d)|"
    r"\b(?=[\w-]*\d)[A-Za-z_]*\d{4,}[\w-]*|\b[\da-f]{8}-[\da-f-]{12,}\b|"
    r"\b[0-9a-f]{25,}\b",
    re.I,
)


def mask(text):
    require(isinstance(text, str) and text.strip(), "Empty customer-facing string")
    clean = SENSITIVE.sub("[masked]", text)
    check_clean(clean)
    require(
        not re.search(
            r"(?:<\|(?:begin|channel|start|end)|<think>|</think>|reasoning_content)", clean, re.I
        ),
        "Review possible service markup before publishing",
    )
    return clean


def projection(folder, source, out, limit=None):
    code = folder.name.split("_")[1]
    ref = json.loads(gzip.decompress((source / (code + ".private.json.gz")).read_bytes()))
    require(
        not ref["gaps"]
        and digest(ref["rows"]) == read("checks/legacy.json")["arms"][code]["digest"],
        "Unverified cohort",
    )
    expected = {(task, trial): x for task, trial, *x in ref["rows"]}
    ids = json.loads((ROOT.parent / "experiments/telecom/tasks.json").read_text())
    aliases = {v: k for k, v in ids.items()}
    records = defaultdict(list)
    for line in (folder / "chat_view.jsonl").open():
        v = json.loads(line)
        records[v["task_id"], v["seed"]].append(v)
    input_rows = json.loads((folder / "results.json").read_bytes())["simulations"]
    ordered = sorted(input_rows, key=lambda x: (aliases[x["task_id"]], x["trial"]))
    counts = Counter()
    views = []
    for sim in ordered[:limit]:
        task, trial = aliases[sim["task_id"]], sim["trial"]
        _, _, lengths, tools, _, _, sha = expected.pop((task, trial))
        require(digest(sim) == sha, "Source changed")
        lines = records[sim["task_id"], sim["seed"]]
        last = max(v["attempt"] for v in lines)
        views_by_text = defaultdict(set)
        for v in lines:
            if v["attempt"] == last:
                views_by_text[v["agent_text"]].add(v["customer_sees"])
        events = []
        seen = []
        actions = Counter()
        for i, m in enumerate(sim["messages"]):
            role = m["role"]
            text = m.get("content")
            if role == "assistant":
                if m.get("tool_calls"):
                    for a in m["tool_calls"]:
                        require(
                            re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,95}", a["name"]),
                            "Invalid tool name",
                        )
                        events.append(["tool", a["name"]])
                        actions[a["name"]] += 1
                    continue
                if not text or i == len(sim["messages"]) - 1:
                    continue
                [sent] = views_by_text[text]
                original, visible = mask(text), mask(sent)
                if original != text or sent != visible:
                    counts["masked_turns"] += 1
                if not events:
                    events.append(["greeting", visible])
                    continue
                n = len(sent.split())
                seen.append(n)
                events.append(
                    [
                        "reply",
                        visible,
                        n,
                        original if original != visible else None,
                        len(text.split()),
                    ]
                )
                counts["draft_differences"] += int(text != sent)
                counts["replies"] += 1
            elif (
                role == "user"
                and text
                and not m.get("tool_calls")
                and not text.strip().startswith("###")
            ):
                t = mask(text)
                events.append(["user", t])
                counts["masked_turns"] += int(t != text)
                counts["user"] += 1
        require(
            dict(actions) == tools and seen == lengths and events[0][0] == "greeting",
            "Transcript differs from verified totals",
        )
        counts["tools"] += sum(actions.values())
        counts["episodes"] += 1
        views.append([task, trial, sha, events])
    require(limit or not expected, "Incomplete input")
    # Up to eight complete tasks per object. Do not split a task across objects.
    receipt = {}
    for i in range(0, len(views), 32):
        batch = views[i : i + 32]
        part = str(i // 32).zfill(2)
        payload = {
            "schema": "comtax.dialogue/1",
            "plan": plan_hash(),
            "arm": code,
            "part": part,
            "rows": batch,
        }
        size = len(wire(payload))
        require(size < 950000, "Transcript packet too large")
        check_clean(payload)
        h = digest(payload)
        private_write(out / (code + "." + part + "." + h + ".json"), payload)
        receipt[part] = {"digest": h, "bytes": size, "n": len(batch)}
    result = {"arm": code, "parts": receipt, "counts": dict(counts)}
    private_write(out.parent / (code + ".receipt"), result)
    print(code, dict(counts), max(x["bytes"] for x in receipt.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("source", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--limit", type=int)
    opt = p.parse_args()
    projection(opt.folder, opt.source, opt.out, opt.limit)
