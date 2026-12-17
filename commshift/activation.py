"""Score immediate tool-call timing under different reads of an identical prefix."""

from math import exp, sqrt
from statistics import fmean, median, stdev

from .common import close, group, require, rows, save, unique

PATHS = {
    "b0_00": "spelling",
    "q_08": "final_swap",
    "b1_15": "ten_words",
    "before": "control",
    "q_07": "earlier_swap",
    "q_15": "both_swaps",
}


def summarize(out):
    data = rows("telecom/activation.csv")
    lookup = unique(rows("telecom/cases.csv"), "case")
    require(len({r["task"] for r in lookup.values()}) == 154, "Duplicate replay task")
    require(
        sorted(int(x["replay_order"]) for x in lookup.values()) == list(range(1, 155)),
        "Bad replay batch order",
    )
    unique(data, "case", "path")
    cases = group(data, "case")
    require(len(cases) == 154 and cases.keys() == lookup.keys(), "Bad case mapping")
    require(
        {int(k) for (k,) in cases} == set(range(1, 155)), "Case numbers must run from 1 through 154"
    )
    paths = {r["path"] for r in data}
    require(len(paths) == 120 and set(PATHS) <= paths, "Unknown intervention grid")
    scores = []
    for (n,), xs in sorted(cases.items(), key=lambda x: int(x[0][0])):
        require(len(xs) == 120, "Incomplete intervention grid")
        item = dict(case=int(n), task=lookup[n,]["task"])
        for x in xs:
            # Temperature and normalization are applied to the entire vocabulary.
            # A two-way softmax over just open and wait would give the wrong quantity.
            expected = exp(float(x["open_logit"]) / 0.6 - float(x["log_normalizer"]))
            p = float(x["probability"])
            require(0 <= p <= 1, "Invalid probability")
            close(p, expected, "Opening-token probability", 1e-5)
            if x["path"] in PATHS:
                key = PATHS[x["path"]]
                item[key] = 100 * p
                item[key + "_margin"] = float(x["open_logit"]) - float(x["wait_logit"])
        require(
            item["spelling"] == item["control"]
            and item["spelling_margin"] == item["control_margin"],
            "Control intervention changed a score",
        )
        scores.append(item)
    save(out / "figure3_cases.csv", scores)
    table = []
    for name in PATHS.values():
        differences = [x["spelling"] - x[name] for x in scores]
        gap = fmean(differences)
        half = 1.97559099 * stdev(differences) / sqrt(len(differences))  # t(153), two-sided 95%
        table.append(
            dict(
                path=name,
                case33=scores[32][name],
                mean=fmean(x[name] for x in scores),
                reduction=gap,
                low=gap - half,
                high=gap + half,
                median=median(differences),
                favored_call=sum(x[name + "_margin"] > 0 for x in scores),
                tied=sum(x[name + "_margin"] == 0 for x in scores),
                to_wait=sum(x["spelling_margin"] > 0 > x[name + "_margin"] for x in scores),
                to_call=sum(x["spelling_margin"] < 0 < x[name + "_margin"] for x in scores),
            )
        )
    save(out / "figure3_lookup.csv", table)
    return {r["path"]: r for r in table}
