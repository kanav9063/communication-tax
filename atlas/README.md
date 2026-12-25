# ComTax v2

**Can we change how an agent communicates without changing how it does the work?**

A support agent can ask the customer a question or inspect the account with a tool. A request for a shorter reply could change either choice. We vary who receives the writing instruction, record both sides of each conversation, and grade the task and the communication separately.

[Design](docs/design.md) · [Measuring instruction following](docs/measurements.md) · [Evidence and review](docs/evidence.md) · [Environment checks](docs/environments.md) · [Worker protocol](docs/worker.md) · [Capacity](docs/capacity.md) · [Owner dashboard](https://comtax-experiment-atlas.kanav9063.chatgpt.site/)

## Code map

1. [Registry and assignments](comtax/plan.py) define the unit of comparison. [Placement](comtax/placement.py) keeps all arms of a task and repeat together.
2. [One pilot](pilot.py) and [bounded study batches](study.py) use the same [worker boundary](ops/worker.py). The latter validates [a reviewed decision](ops/qualification.py) before any requests. Its default mode is a dry run.
3. [Routing](comtax/routing.py) controls which messages each participant sees. [Adapters](comtax/adapters/) execute the native tasks. [State recording](comtax/observations.py) stays out of the model prompts.
4. [Evidence](comtax/ledger.py) and [independent replay](comtax/audit.py) preserve every attempt. [Action counts](comtax/activity.py) and [behavior analysis](behavior/) grade sealed traces.
5. [Review](comtax/review.py) selects traces to inspect. [Site export](comtax/site.py) and [the private mirror](comtax/publish.py) expose approved fields only.

## What this branch contains

This is an evaluation plan, a testable implementation and a set of verification records. The plan covers **476 distinct problems** represented by **750 task–setting rows**. The active plan contains six solver slots, two repeats and 522 combinations of setting, solver and instruction. Endpoint checks determine which slots can run. The design deliberately varies model and prompt coverage by wave. The [registry](catalog/study.json) and [task list](catalog/matrix_tasks.csv) specify the denominator before scoring.

| Wave | Scope | Independent solves | Edits of an existing answer |
|---|---|---:|---:|
| P0 | Gemma and Haiku, ten settings, five writing targets and two baselines. Five extra notice controls on published Telecom. | 35,660 | 3,420 |
| P1 | Four additional solvers on published Telecom | 14,784 | 0 |
| P2 | Four settings, two solvers, fourteen additional writing targets | 36,008 | 2,520 |
| **Active plan** | **92,392 records** | **86,452** | **5,940** |

On December 25, after collection began, the owner retired the literal “Be concise” instruction and the paired editor. The [dated amendment](catalog/checks/enrollment.json) excludes both across every task and model. The original 570 combinations and 100,856 identifiers remain immutable for audit. `python3 -m ops.intake` prints the amended counts. A slot in either plan is not a completed trial.

A derived edit has no independent task grade. For example, rewriting the final explanation after a patch has been submitted cannot affect the tests. The full-size [offline rehearsal](catalog/checks/load.json) uses scripts, so its task grades must never be reported as model performance. The dashboard keeps historical data, fixtures, pilots and the v2 study separate.

## Run one case without credentials

Use a clean checkout with Python 3.11 or 3.12. The core checks use the standard library. Set a fresh output directory outside Git. The commands below make no model calls.

```sh
cd atlas
umask 077
export PYTHONDONTWRITEBYTECODE=1
out="$(mktemp -d)"
python3 first_case.py "$out/one.sqlite"
python3 -m comtax.plan "$out/plan"
python3 -m unittest discover -s tests
python3 -m comtax.fixture "$out/routes"
python3 -m comtax.forecast > "$out/scenarios.json"
```

The first case sends a 15-word scripted draft through the Silent route. The recipient receives 10 words, the original draft remains available to the solver, and the audit reopens the journal and checks its contents. The routing test exercises one example per cell and verifies a restored copy. Keep the output directory private.

## Explore the dashboard locally

Use Node.js 22 or newer. The local preview keeps its data in process memory. It starts with the registered plan and scripted examples. Private records and hosting credentials are excluded from this branch.

```sh
python3 -m ops.dashboard web/data.json
node web/build.mjs
node web/test-uptake.mjs
node web/test-server.mjs
node web/preview.mjs
```

Open <http://127.0.0.1:4173>. Inspect the task roster, [prompt registry](catalog/prompts.json), routing diagram and budget. Select the evidence view to compare matched runs. The hosted version reads a private object store and refreshes when approved evidence is mirrored. Deployments and paid provider calls are separate operator actions.

One optional plain-language skill is private. Its two routes have a visible placeholder and [locked hashes](catalog/style-lock.json) in this checkout. An authorized operator can set `COMTAX_STYLE_FILE` to the original UTF-8 instruction file before building the private dashboard or running those routes. The program checks the content hash. A placeholder works in offline fixtures only. All other prompt text is included.

## Read the verification records

- [Customer assignment](catalog/checks/customers.json) records how the same simulated user is held fixed across solvers and conditions. The [joint audit](docs/evidence.md#compare-batches-before-pooling-results) checks for differences that a review of one solver in isolation could miss.
- [Protocol](docs/design.md) explains what changes in each comparison and which conclusions each contrast supports.
- [Snapshots and scores](docs/evidence.md) covers retries, missing data, retained provider fields, later annotations and the review queue.
- [Environment checks](docs/environments.md) distinguishes real task loading and native evaluation from scripted model answers. Official repository execution requires separate image checks.
- [Planning assumptions](docs/capacity.md) explains how to recompute wall time, API spend and storage. A placement file never reserves a machine.
- The [earlier release](https://github.com/kanav9063/communication-tax/tree/5f0739cac72386b4284933d6da62a22a75c01707) contains the original results. Nothing in this branch retroactively changes that protocol.

Public files include code, prompt templates, identifiers, checksums and aggregate verification receipts. Obtain third-party tasks, environments and models separately under their own terms. Keep real journals, benchmark contents, prompts populated with user data, patches, judge notes, returned reasoning and credentials outside this repository.
