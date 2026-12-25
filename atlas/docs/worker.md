# Follow a single attempt

A single work order names the problem, solver, instruction route and repeat. The order is independent of the outcome. For instance, `published.gemma.cap10-silent.001.1` means the first registered published Telecom task, Gemma, a ten-word editor the solver does not know about, first repeat. The number is the ordinal in the registered task list. Use the manifest to find the upstream task ID.

## Where each part runs

1. **Coordinator.** Resolve the exact run with `by_id`. In [dispatch](../comtax/dispatch.py), `job_for` binds the plan, code, task hash and lane. Study jobs require the registered placement, versioned environment and release decision. A prompt file edit invalidates the binding. A job record by itself cannot approve any work.
2. **Worker.** Use a fresh, nonroot process with no network. Mount the project and its native benchmark read-only, a small temporary filesystem and one private results directory. Do not expose a home directory, cloud credentials, a container socket, another worker's store or an answer key to a model shell. Apply hard CPU, memory and time limits. Keep each SQLite journal on a local disk visible to the host and the worker.
3. **Host.** Hold the authorized connection outside the container. The [relay](../comtax/relay.py) uses two anonymous pipes. Before an outgoing call, the worker commits the request to its journal and sends a sequence number and body digest. The host checks the committed record, job, endpoint and call count, independently serializes the request and checks that digest. A missing or extra request stops the attempt. The worker cannot supply a URL.
4. **Environment.** The appropriate adapter handles tool calls and simulator responses. A communication rule applies only to the selected text boundary. Compare the [five information paths](design.md). For a conditional final edit, the baseline must already exist in the same journal. The editor cannot change its task outcome.
5. **Close.** Record the answer and native grade. The worker adds diagnostics. The host separately verifies the event chain, last provider response, outcome and scores. Preserve failed starts, logs and receipts even when the process exits early. Reopen the journal and inspect outstanding attempts before any new work.
6. **Review.** Run [the full census](evidence.md#close-a-model-batch) before releasing results. Archive and test a restored copy independently. A passing schema check cannot establish whether a draft lost a condition or a Hinglish reply sounded natural.

## Reproduce the two-process check

First build the scripted native Telecom journal using the [environment guide](environments.md#native-checks-by-environment). Use an isolated worker command prepared for that runtime. In the example below, `$project` is the absolute path to the checkout root, `$tau` is the read-only native package and data directory, `$image` is a locally built immutable image ID and `$out` is a private absolute directory. The Python path shown assumes the recorded Python 3.12 environment. The worker must be able to use that interpreter and its libraries. Pick a fresh numbered name owned by the operator. No provider or cloud account is used here.

```sh
cd "$project/atlas"
umask 077
case_id=published.gemma.cap10-silent.001.1
python3 -B verify_relay.py "$out/telecom.sqlite" "$case_id" "$out/replay" \
  timeout -k 10 240 docker run --pull never --rm -i --network none \
  --name codex-comtax-replay-1 --cpus 3 --memory 3g --read-only \
  --user "$(id -u):$(id -g)" --cap-drop ALL --tmpfs /tmp:rw,noexec,size=384m \
  -v "$project:/project:ro" -v "$tau:/tau:ro" -v "$out/replay:/results:rw" \
  -e PYTHONPATH=/tau/src:/tau/.venv/lib/python3.12/site-packages:/project/atlas \
  -e LITELLM_LOCAL_MODEL_COST_MAP=True -e OPENBLAS_NUM_THREADS=1 -e HOME=/tmp \
  -w /project/atlas "$image" /tau/bin/python3.12 -B -m comtax.relay /results/run.sqlite
```

The wrapper creates the fresh replay directory before starting the worker. It compares the serialized requests, tools, scores and outcome with the source, closes the journal and reopens it. Worker diagnostics go to `worker.log`. The [ten replays](../catalog/checks/relay.json) use all six non-repository settings. The number of real model requests is zero. The only normalized field during scripted comparison is the variable [Banking search timer](environments.md#interpret-the-exceptions). The relay still checks the precise request presented on that run.

The stdio relay deliberately rejects a repository solver job. A coding session must start with a qualified [issue environment](environments.md#qualify-an-actual-issue) and use the independent grading workspace. Never give the offline model shell the host pipe.

## Check the private dashboard offline

```sh
python3 -B -m comtax.site catalog web/data.json
node web/build.mjs
python3 -B verify_mirror.py "$out/mirror.json" "$out/replay/run.sqlite"
```

The [readback check](../catalog/checks/mirror.json) connects the Python publisher to a local JavaScript worker and an in-memory bucket. It delivers an initial record, adds communication scores, then adds tool and action scores. An identical retry must preserve the grade IDs. Across ten runs it checked 152 IDs. The publisher must reject a readback that loses a score or a diagnostic value. These operations never write to the deployed site.

An approved production mirror has a separate identity and uses the owner-only site. Publish the minimum fields needed for review. The authoritative copy of a trial and its complete returned reasoning fields remains the private journal. Some providers expose summaries, counts or no reasoning text. Never infer missing text from a model name.

### Deliberate pauses

A repeated user-simulator refusal can invalidate a task before any outcome exists. Preserve each attempted journal and its classification. Put the exact untouched IDs under a private per-worker `pauses/*.json` record. The record contains a schema version, the original plan hash, worker number, UTC observation time, the reason `simulator-refusal` and a sorted unique list of run IDs. The admission check rejects a block containing any of them. Paused IDs stay in the original assignment count as a subset of unstarted work. An active or previously started ID listed as paused raises an alert instead. Report how much of each comparison is missing. A paused case is never counted as a failed answer or a successful one.

### A dropped relay during a call

A worker can disappear while its host is waiting for an answer. For a broken pipe near the 2,400-second dialogue worker limit, retain the original failure. A missing response leaves the price of that request unknown. A failure at that time provides no evidence of a task outcome or of the exact cause of the disconnect.

The optional [relay check](../ops/relay_stop.py) requires a matching failure in both ledgers, one unanswered solver request, no retries and no scores. Ordinary workers still stop on this incident. An operator must verify and record its digest before releasing untouched work. Never substitute a second request for the missing response. The offline recovery of an already complete, grade-bearing ledger is a separate procedure.
