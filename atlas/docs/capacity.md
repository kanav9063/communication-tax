# Time, cost and the launch decision

A roster is an experiment contract, never permission to launch the campaign. The estimates below assume all four worker reservations are available and seven Vertex endpoints can serve the workload. Verify both assumptions on the actual project before making a deadline commitment.

## Budget model

| Scenario | API estimate | Balanced queues | Actual placement model | Trace storage |
|---|---:|---:|---:|---:|
| Fast | $9,303 | 50.9 h | 51.4 h | 165.7 GB |
| Planning | $18,254 | 80.7 h | 80.7 h | 219.5 GB |
| Slow | $68,602 | 211.1 h | 211.3 h | 378.9 GB |

These are scenarios for two repeats, not observed completion times. The [rate snapshot](../catalog/study.json) and [workload assumptions](../catalog/planning.json) use USD per million tokens. Check [partner rates](https://cloud.google.com/model-garden/partner-models/pricing) and [Google model rates](https://cloud.google.com/model-garden/pricing) for the actual serving region and contract. The central estimate assumes a 40% solver cache hit rate where priced and 80% for eligible simulator calls. With zero cache hits and the same volume, budget about $38,400 for APIs. Compare actual usage per role and include calls from failed attempts.

The planning case assumes 20 minutes per repository solve, 150 seconds per other solve, 18 seconds of extra startup for CAR, two seconds per editor call, 75% utilization, a 15% retry reserve and four hours of setup. A prior Telecom cohort informs token sizes. Repository time and cache performance remain assumptions. Storage excludes replicas, images, worktrees, source datasets and filesystem overhead. The default estimate omits compute rental, storage charges, review labor and the cost of waiting for approval. Replace zero prices in the dashboard if those services are billed.

Run from `atlas` with a new private output directory.

```sh
python3 -m comtax.forecast
python3 -m comtax.throughput
python3 -m comtax.allocation "$out/placement"
cmp "$out/placement/blocks.json" catalog/blocks.json
cmp "$out/placement/placement.json" catalog/checks/placement.json
```

- The [worker map](../catalog/checks/placement.json) assigns 4,232 matched blocks. All interventions for the same setting, task, solver and repeat have one owner, including conditional edits that need an earlier baseline. The two repeats use different planned workers. Keep a given run, its retries and its dependent edits in the same journal.
- The proposed code and other slot counts are 32/16, 32/16, 18/20 and 18/20. CAR consumes one of the other slots and extra memory. At peak concurrency, its slot ceilings are 16, 16, 1 and 1. Every admission requires fresh host memory and free disk checks. The model reserves 16 GiB for host use in addition to 40 GiB free and leaves 500 GiB disk free per machine.
- [Timeline](../catalog/checks/timeline.json) replays the assignment table. Continuous queues take about 81 hours in the planning scenario. Waiting for P0 and P1 before P2 within each repeat raises that estimate to 93 hours. Serializing all waves and repeats takes about 96 hours before any human delay. Permit work only after its own checks pass. A blocked cohort and its dependent edits stay blocked.
- Approximately 4.10 million requests precede the retry reserve. For a 96-hour target, average demand is about **855 requests and 7.04 million tokens per minute** during the active window. Check each endpoint, especially the shared simulator and judge, which alone needs about 341 requests and 2.37 million tokens per minute. The budget calculator accepts project and per-model limits. Leaving a limit blank or zero does not verify capacity. Actual throughput can be lower because of bursts, latency, failures or regional limits.
- The [full scripted audit](../catalog/checks/review.json) selected 2,660 attempts. At two minutes each, that is about 89 reviewer hours. Actual selections depend on outcomes and alerts. Inspect completed groups as they arrive. Separate quality ratings need additional reviewers.

## Before releasing a batch

1. Check the source receipt, pinned task identity, model, environment image, setup revision, tool list, step limit, working directory, credentials boundary and evaluator for that batch.
2. Establish a known pass and an informative failure with native evaluation. A working parser alone is insufficient for a coding image. Review all evidence from a small paired pilot. Inspect the solver and user histories, result coverage, tool validity, actual exposure of reasoning fields and delivered text.
3. Reconcile measured cost, wall time, quota, cache usage, memory peak, image size and replicated storage. Include the simulator, communicator and graders. Do not extrapolate from a single response alone.
4. Save an explicit approval and independent provider, environment, capacity, replica and scoring receipts. [Release validation](../comtax/release.py) binds them to a plan, runtime, worker, group and revision. Receipt hashes provide consistency checks. They cannot attest that a person granted permission or that an external service is up.
5. During execution, stop an affected group on configuration drift, unpriced responses, missing artifacts, failed restores, repeated tool-format errors or a broken grader. Keep outcomes, failed attempts and the incident log. Never silently swap endpoints or treat an infrastructure failure as task failure.

The scripts here do not start remote workers or dispatch the study.

### Reviewed host allocation for dialogue workers

A decision can specify `"resource_profile": "tau-1x2"` for a fresh Telecom or Banking group. Every arm in the group receives one CPU and 2 GiB for its local environment. Standard runs keep two CPUs and 4 GiB. SQL, CAR and repository workers cannot opt in. The hosted models, tools, images, prompts, step limits, timeout, user and graders stay the same. The qualification evidence records the profile, CPU ceiling and memory ceiling. Include this allocation when comparing elapsed times.

Before using this allocation, check live memory peaks on the original workers and replay scripted requests for each environment offline. Start with a single task. Inspect timeouts, throttling, memory and incomplete attempts by profile before expanding. Keep the profile on a continuation. Check the sum of concurrent batch ceilings across the host separately from the per-batch guard.
