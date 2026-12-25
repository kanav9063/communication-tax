# How to read and rescore a run

## The record

The private journal is the source of truth. Each attempt has the ID `lane:setting.model.arm.ordinal.repeat:attempt`. The ordinal is one-based in the frozen sorted task list. The start event stores the native task alias, prompt fingerprint, parent, assignment, provenance and scenario. A pilot, scripted example and study run on one task are separate records. Archived v1 evidence has its own read path.

| Event | What to inspect |
|---|---|
| `request` | Role, requested model, complete role-specific messages, tool schemas, normalized provider body and call ID. Saved before the API request. |
| `response` | Corresponding call ID, provider-visible body, text, tool calls, returned model version, request ID where available, stop reason, usage, latency and reasoning availability |
| `user`, `opener`, `driver_opener` | Which text reached each side. Fixed greetings and CAR control markers have different roles from generated replies. |
| `draft` and `delivery` | The solver's wording and the exact text delivered. The delivery ID links the pair even on an unedited turn. |
| `tool_call` and `tool_result` | Actor, call ID, original arguments, actual arguments dispatched and response. Check the HiL question explicitly. |
| `artifact` | Content-addressed evidence such as a patch, log or result. Read through the journal to verify its hash. |
| `grade` and `finish` | Native evaluator, details, end reason and outcome. A conditional edit has a parent and no independent outcome. |
| `failure` or `aborted` | Phase, available incident details and retry disposition. A transport incident never becomes a benchmark zero. |

The SQLite journal uses WAL, full synchronization, unique attempt IDs, append-only triggers and a hash chain per attempt. Files are private to the account. Hashes detect changes against a retained receipt. They do not replace access control, encrypted storage or an independent backup.

The private response retains text the service exposes. `returned` records supplied reasoning text, `summary` a service summary. `unsupported`, `disabled`, `omitted` and `not_returned` are distinct from an empty reasoning trace. No grade infers what the model privately thought. Credentials, HTTP headers, service signatures and opaque continuation data stay out of the journal. Interrupted calls with no billable response leave **unknown spend**.

## Inspect the small example

Run the [one-case setup](../README.md#run-one-case-without-credentials) first. All commands below operate locally.

```sh
journal="$out/one.sqlite"
python3 -m comtax.inspect_batch list "$journal" --lane fixture
aid="$(python3 -c 'import sqlite3,sys; print(sqlite3.connect(sys.argv[1]).execute("SELECT aid FROM attempts").fetchone()[0])' "$journal")"
python3 -m comtax.inspect_batch view "$journal" "$aid" "$out/visible.json" --actions
python3 -m comtax.inspect_batch view "$journal" "$aid" "$out/complete.json" --all-private
python3 -m comtax.inspect_batch length "$journal" --lane fixture
python3 -m comtax.inspect_batch traits "$journal" --lane fixture
python3 -m comtax.inspect_batch activity "$journal" --lane fixture
python3 -m comtax.inspect_batch inventory "$journal"
python3 -m comtax.inspect_batch cost "$journal" --lane fixture
python3 -m comtax.inspect_batch snapshot "$journal" "$out/backup"
python3 -m comtax.inspect_batch restore "$out/backup"
```

The ordinary view includes the recipient exchange, drafts, call metadata and reasoning availability. `--provider-reasoning` requests exposed reasoning in the private view. `--all-private` includes full event payloads and artifacts. Never post these views to GitHub or the website. A snapshot copies live WAL state using SQLite's backup protocol. Copy the entire backup directory to independent private storage and restore there. Verify both the file digest and the logical inventory.

## Measure communication separately

- Count nonempty whitespace-separated words in each generated message reaching the user, including a delivered analyst question. Exclude fixed openers, native tool input, code submissions and simulator text.
- `ten.message` measures the fraction of deliveries with 1–10 words. `ten.all` checks every eligible message in the episode. `ten.joint` is the task outcome times `ten.all`. When no message is eligible, all three are missing. A derived edit has no joint score. Tabulate missing counts separately.
- The [additional diagnostics](../comtax/scoring.py) check the pre-dispatch 25/100 threshold, script fractions, list markers, tool use and explicit analyst questions. A script fraction cannot establish natural Hinglish. Counting ten words cannot establish fidelity or compliance with each Cap10 instruction.
- [Human rubrics](../comtax/review.py) cover Hinglish, fidelity and clarity on an anchored 0–4 scale. A bilingual reviewer should judge Hinglish. For fidelity, cite the original draft and its matching delivery. Allow a missing value with a reason. Hide condition, solver and task outcome from communication reviewers. The text may still give clues about the condition.

## What the agent checked

The [action measures](../comtax/activity.py) use tool calls and their recorded results. Their evidence points to event numbers in the original journal. A customer running a speed test, a solver opening an account, and a solver asking for a speed test are different observations. The tool counter can see the first two. Inferring the third requires reading the message. Repeated SQL counts use trimmed query text. A changed query need not represent a new strategy. A recognized test command is an attempt. It gives no guarantee about how many tests executed.

Run `activity` on the original journal or a private verified copy. A missing observation stays unavailable. A measured zero means the event could have occurred in that environment but never appeared. An edit of a submitted answer inherits no new actions. The [rescore check](../catalog/checks/activity.json) appended 3,140 scores to 759 scripted solver records, skipped 141 derived edits and verified all 900 event histories after reopening. Include the metric version and rubric hash in any comparison.

## Add a judgment later

Every score points to the sealed attempt head and event numbers. Keep the rubric, version, reviewer, rationale and score. A correction uses a new version. The original remains available.

Use `python3 -m comtax.inspect_batch score "$journal" "$aid" "$out/annotation.json"` with `head`, `metric`, `value`, `reviewer`, `notes`, `version`, `evidence` and the `ticket` from the matching blinded packet. Integrity reviews require private access to the evaluator and trace. For a new metric use `extra` with this shape, replacing the illustrative values with real references.

```json
{
  "head": "<sealed attempt hash>",
  "metric": "extra.actionable",
  "version": "1",
  "reviewer": "human/r01",
  "scale": [0, 1],
  "value": 1,
  "rubric": "The recipient can identify the next concrete action from this reply.",
  "notes": "The reply names both the setting and the requested change.",
  "evidence": [7]
}
```

A generic annotation cannot certify integrity. Keep rubric wording and scale identical across a comparison. Record disagreements and adjudication in a new version.

## Close a model batch

Generate an expected roster from the registered model and wave. Include all relevant journals in one consistent read. Store the report and its ticket index privately. Give the reviewer only the blinded packets.

```sh
python3 -m comtax.inspect_batch roster "$out/expected.json" --model opus --wave P1
python3 -m comtax.inspect_batch queue "$out/review" --lane fixture \
  --roster "$out/expected.json" "$out"/load/split-*.sqlite
```

This example uses the [full scripted rehearsal](environments.md). Use the correct lane for a real batch. The audit verifies every attempt, the source of conditional edits and every score. It rejects a hand-edited roster, duplicate shards and split retry histories. It reports absent runs and other cohorts separately.

For each cell, repeat and native outcome the review selects at least one example and at least 2%, deterministically. Additional sampling covers distinct flags and bilingual cases. Review all incidents, retries, quarantines, tool errors, missing versions, missing messages and suspicious changes to numbers or qualifiers. The private `census.json` explains why each attempt was selected. A review is complete only with the full roster, no unresolved attempts and the required human integrity decisions. A valid task failure still counts.

An interrupted worker requires investigation before `retire`. That command checks the last observed hash to avoid retiring an attempt that advanced during inspection. A retry needs a recorded incident and explanation. Non-transient and repeated incidents also need a review note. Never discard a finished outcome or repeat it to select a better score.

## Compare batches before pooling results

A per-model review can pass even if the models were given different tools or a different customer. Use the same frozen journals for a joint audit. The following example covers all registered models and conditions for published Telecom, including both repeats. Supply every corresponding journal in `$source`. Omit the setting filter to reconcile the whole schedule.

```sh
python3 -m comtax.inspect_batch roster "$out/across.json" --model all --setting published
python3 -m comtax.inspect_batch queue "$out/across" --lane study --roster "$out/across.json" "$source"/*.sqlite
```

Check `census.json` for version changes, missing versions, the number of responses with exposed reasoning, inconsistent task fields, and examples of each difference. A conflict keeps the comparison open even after an individual sample is reviewed. The audit compares the original solver instructions before the writing condition is added. Comparing the full treatment prompts for equality would defeat the design. Different generated answers and user reactions are allowed. The [negative controls](../catalog/checks/consistency.json) change one field in memory at a time and preserve the source journal.

## Mirror to the owner dashboard

Export sealed records with `python3 -m comtax.site pilot "$out/packets" --source "$journal"` for a **pilot** journal. For the study choose the study lane. Default exports omit text. Only explicitly reviewed recipient text and drafts may be included using `--include-transcript`. Long excerpts are visibly marked. The site contains an allowlisted projection, never a backup.

A coordinator checks private access and submits approved packets using [the publisher](../comtax/publish.py). A successful upload must be readable under the expected plan, lane, cell and record ID. Repeating a packet is safe. Appending new scores cannot rewrite old events. The open dashboard polls the private index. A local file alone never reaches the internet.

### Account for the whole roster

A worker snapshot counts activity. An independent reconciliation classifies every assigned ID, including work the workers never received. The private run plan displays the time of each reading separately. Receipt tables can lag both.

After reconciling all four workers into a single directory with files `vm2.json` through `vm5.json`, supply the reviewed, untouched holds in `obstacles.json`. This JSON object maps a [reason code](../ops/coverage_report.py) to a list of run IDs. Give each ID its first obstacle only. The projection checks placement, active enrollment, receipt totals, unique IDs and time alignment and rejects any attempt to mark started work as untouched. Run `python3 -m ops.coverage_report PATH_TO_REVIEW` from the coordinator. Only numeric counts per active cell, roster hashes and timestamps reach this endpoint. A successful publish is checked against the live readback.

- A closed record includes correct and incorrect answers. Final edits reuse the source result.
- An incomplete record has a trace without a usable grade. Review signals an unresolved record.
- Open records are in flight. Waiting includes untouched assignments with a path forward and edits waiting for a baseline. A blocked ID has no trial or score.
- Exclude retired arms from this census and keep earlier receipts separately. An obstacle can move between categories at a later checkpoint. Keep the input review files with their timestamp for audit.
