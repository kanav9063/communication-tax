"""Capacity model. Prices are estimates, never billing or verified throughput."""

from collections import Counter
from math import ceil, isfinite

from .optional_style import length
from .plan import MODELS, SETTINGS, STUDY, cells, prompt, read, require

P = read("planning.json")
RATES = {**MODELS, **P["service"]}


def cost(model, usage):
    """Normalized input INCLUDES cache writes and cache reads. Output includes billed thinking."""
    rate = RATES[model]
    i, o = usage["input"], usage["output"]
    read_n, write = usage.get("cache_read", 0), usage.get("cache_write", 0)
    require(
        all(type(x) is int and x >= 0 for x in (i, o, read_n, write)) and read_n + write <= i,
        "Invalid usage",
    )
    require(read_n == 0 or rate.get("read") is not None, "No confirmed cache price")
    require(write == 0 or model in ("haiku", "opus", "sonnet"), "Unpriced cache write")
    factor = 5 if model == "haiku" and i > 100000 else 1
    return (
        factor
        * (
            (i - read_n - write) * rate["input"]
            + read_n * (rate["read"] or 0)
            + write * rate["input"] * 1.25
            + o * rate["output"]
        )
        / 1_000_000
    )


def resource_check(machine):
    used_cores = 2 * machine["code"] + machine["other"]
    used_ram = machine["code"] * machine["codeGB"] + machine["other"] * machine["otherGB"]
    limits = P["limits"]
    require(all(type(x) is int and x >= 0 for x in machine.values()), "Invalid machine")
    require(used_cores <= min(machine["cores"], limits["maxCores"]), "CPU reservation")
    headroom = machine["ram"] - limits["hostGB"] - limits["reserveGB"] - used_ram
    extra = max(limits["carGB"] - machine["otherGB"], 0)
    require(headroom >= 0 and machine["disk"] > limits["reserveDisk"], "Worker headroom")
    car_slots = min(machine["other"], headroom // extra if extra else machine["other"])
    return dict(
        cores=used_cores,
        ram=used_ram + car_slots * extra,
        carSlots=car_slots,
        spareGB=headroom - car_slots * extra,
        availableDisk=machine["disk"] - limits["reserveDisk"],
    )


def allow_start(machine, code, other, cars, *, free_ram, free_disk, next_kind, scratch):
    """With the dispatch lock held, check both nominal slots and live free resources.
    Other includes CAR. Resources are GiB. A start always requires a fresh sample.
    """
    limits = P["limits"]
    ceiling = resource_check(machine)
    require(
        all(type(x) is int and x >= 0 for x in (code, other, cars)) and cars <= other,
        "Invalid live counts",
    )
    require(next_kind in {"code", "other", "car"}, "Invalid slot kind")
    require(all(isfinite(x) and x > 0 for x in (free_ram, free_disk, scratch)), "Stale capacity")
    requested = {"code": machine["codeGB"], "other": machine["otherGB"], "car": limits["carGB"]}[
        next_kind
    ]
    return (
        code + (next_kind == "code") <= machine["code"]
        and other + (next_kind != "code") <= machine["other"]
        and cars + (next_kind == "car") <= ceiling["carSlots"]
        and free_ram - requested >= limits["reserveGB"]
        and free_disk - scratch >= limits["reserveDisk"]
    )


def forecast(scenario="planning", *, waves=None, changes=None, workers=None, limits=None):
    knobs = {**P["knobs"], **P["scenarios"][scenario], **(changes or {})}
    machines = workers if workers is not None else P["resources"]
    require(machines and len({d["worker"] for d in machines}) == len(machines), "Worker pool")
    require(
        all(type(x) in (int, float) and isfinite(x) and x >= 0 for x in knobs.values()),
        "Invalid parameter",
    )
    require(
        all(knobs[x] <= 1 for x in ("solverHit", "hit", "auditFraction", "haikuLong")),
        "Invalid fraction",
    )
    for d in machines:
        resource_check(d)
    names = [w["id"] for w in STUDY["waves"]]
    waves = names if waves is None else waves
    require(waves and set(waves) <= set(names), "Unknown wave")
    jobs = P["jobs"]
    utilization = knobs["util"]
    scale = knobs["scale"]
    require(0 < utilization <= 1 and scale > 0 and knobs["rounds"] in (1, 2), "Invalid scenario")
    total = Counter()
    dollars = Counter()
    requests = Counter()
    inputs = Counter()
    outputs = Counter()
    times = Counter(repository=0, standard=0, car=0)
    wave_count = Counter()

    def charge(role, model, job, count, cache, *, extra=0):
        rates = RATES[model]
        misses = rates["input"]
        if rates.get("read") is None:
            cache = 0
        if cache and model in ("haiku", "opus", "sonnet"):
            misses *= 1.25
        rate = (1 - cache) * misses + cache * (rates.get("read") or 0)
        mult = 1 + 4 * knobs["haikuLong"] if model == "haiku" and role == "solver" else 1
        ti = (job["input"] * scale + extra) * count
        to = job["output"] * scale * count
        requests[model] += count * job["requests"]
        inputs[model] += ti
        outputs[model] += to
        dollars[role] += mult * (ti * rate + to * rates["output"]) / 1_000_000

    for cell in cells():
        if cell["wave"] not in waves:
            continue
        s, m, a = [cell[k] for k in ("setting", "model", "arm")]
        info = SETTINGS[s]
        arm = prompt(a, s)
        turn = cell["method"] == "solver"
        category = "repository" if info["coding"] else "standard"
        job = jobs[category]
        count = cell["n"] * knobs["rounds"]
        wave_count[cell["wave"]] += count
        total[cell["method"]] += count
        if turn:
            seconds = knobs["minutes"] * 60 if info["coding"] else knobs["seconds"]
            if s == "car":
                seconds += knobs["carStartup"]
                times["car"] += seconds * count
            times[category] += count * seconds
            total[category] += count
            total["storageMB"] += count * job["sizeMB"] * scale
            extra = sum(length(arm.get(k)) for k in ["instruction", "announcement", "reminder"]) / 4
            charge("solver", m, job, count, knobs["solverHit"], extra=job["requests"] * extra)
            if info["feedback"]:
                kind = (
                    "answerJudge"
                    if s == "hil"
                    else "interactiveCode"
                    if info["coding"]
                    else "simulator"
                )
                charge("user", "sonnet", jobs[kind], count, 0 if s == "hil" else knobs["hit"])
                total["interactive"] += count
            if s == "car":
                charge("policy", "sonnet", jobs["carPolicy"], count, 0)
        if arm["editor_prompt"]:
            n = count * ((4 if s == "hil" else job["edits"]) if turn else 1)
            total["edits"] += n
            charge("editor", m, jobs["editor"], n, 0, extra=length(arm["editor_prompt"]) / 4)
            times[category if turn else "standard"] += n * knobs["editSeconds"]
            if s == "car":
                times["car"] += n * knobs["editSeconds"]
            total["storageMB"] += n * 0.01
        if knobs["auditFraction"]:
            charge("review", "sonnet", jobs["review"], count * knobs["auditFraction"], 0)
    buffer = 1 + knobs["reserve"]
    slots = {
        "repository": sum(m["code"] for m in machines),
        "standard": sum(m["other"] for m in machines),
    }
    slots["car"] = sum(resource_check(d)["carSlots"] for d in machines)
    require(all(slots[k] or not v for k, v in times.items()), "No eligible worker slots")
    duration = {k: v / 3600 * buffer / utilization / slots[k] if v else 0 for k, v in times.items()}
    calls = sum(requests.values())
    tokens = sum(inputs.values()) + sum(outputs.values())
    for v, n in (("rpm", calls), ("tpm", tokens)):
        if knobs[v] > 0:
            duration[v] = n * buffer / knobs[v] / 60
    for m, cap in (limits or {}).items():
        require(
            m in RATES and type(cap) is dict and set(cap) <= {"rpm", "tpm"},
            "Unrecognized provider quota",
        )
        for key, volume in (
            ("rpm", requests.get(m, 0)),
            ("tpm", inputs.get(m, 0) + outputs.get(m, 0)),
        ):
            rate = cap.get(key, 0)
            require(
                type(rate) in (int, float) and isfinite(rate) and rate >= 0,
                "Invalid endpoint limit",
            )
            if rate > 0 and volume > 0:
                duration[m + "." + key] = volume * buffer / rate / 60
    wall = max(duration.values()) + knobs["overhead"]
    hours = knobs["targetHours"] - knobs["overhead"]
    require(hours > 0, "Overhead consumes deadline")
    required = {k: ceil(v / 3600 * buffer / utilization / hours) for k, v in times.items()}
    quota = {
        k: dict(
            rpm=ceil(requests[k] * buffer / hours / 60),
            tpm=ceil((inputs[k] + outputs[k]) * buffer / hours / 60),
        )
        for k in requests
    }
    subtotal = sum(dollars.values())
    vm = knobs["hourly"] * wall * len(machines)
    storage = total["storageMB"] * buffer / 1000 * knobs["storagePrice"]
    return dict(
        scenario=scenario,
        count=dict(total),
        waves=dict(wave_count),
        roles=dict(dollars),
        api=subtotal * buffer,
        total=subtotal * buffer + vm + storage,
        vm=vm,
        storage=storage,
        calls=calls,
        inputs=dict(inputs),
        outputs=dict(outputs),
        wall=wall,
        slotHours=duration,
        slots=slots,
        needed=required,
        quota=quota,
        requests=dict(requests),
        rpm=ceil(calls * buffer / hours / 60),
        tpm=ceil(tokens * buffer / hours / 60),
        diskGB=total["storageMB"] * buffer / 1000,
    )


if __name__ == "__main__":
    import json

    print(json.dumps({k: forecast(k) for k in P["scenarios"]}, indent=2, sort_keys=True))
