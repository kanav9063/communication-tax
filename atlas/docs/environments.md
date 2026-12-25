# What has been verified

The core test suite and local dashboard build use this checkout alone. Native integration checks require separately obtained benchmark materials. Keep benchmark data, reference solutions, messages and credentials off the public branch. Run evaluators in resource-limited, disposable environments with networking disabled. A test that uses a scripted participant checks the adapter, even when the grader is real.

## Ten passes through the experiment

| Pass | Evidence | What would stop a release |
|---|---|---|
| 1. Match the tasks | [Original input digests](../catalog/source-receipt.json), [task identifiers](../catalog/matrix_tasks.csv) and [runtime versions](../catalog/checks/environment.json) | Different issue, revision, manual, tests, persona or database |
| 2. Load both sides | [750 input pairs](../catalog/checks/bindings.json) from Gemma baseline repeat 1 and Haiku Silent Cap10 repeat 2, before any inference | A model or writing condition changes the initial task |
| 3. Check prompt routing | [570 scripted cases](../catalog/checks/routes.json), [all request formats](../catalog/checks/matrix.json), [customer profiles](../catalog/checks/customers.json), [cross-run checks](../catalog/checks/consistency.json) and [repeated integrations](../catalog/checks/repeat.json) | Edited actions, missing drafts, an unedited fallback, or an incorrect history |
| 4. Reset and grade Telecom and Banking | [Native resets](../catalog/checks/tau.json) and [17 scripted paths](../catalog/checks/tau-flow.json) | An empty Telecom repair passes, the revised manual changes starting state or a bank reference action errors |
| 5. Check CAR | [State](../catalog/checks/car.json) and [policy](../catalog/checks/car-flow.json) separately | A working vehicle state masks a policy violation, a malformed driver response escapes or the policy grader fails |
| 6. Check SQL | [Grading](../catalog/checks/sql.json), [question routing](../catalog/checks/channels.json), [120 scripted episodes](../catalog/checks/sql-flow.json) and [portability](../catalog/checks/portable.json) | A missing database counts as a wrong answer or a clarification leaks the answer key |
| 7. Inspect coding inputs and grades | [Verified](../catalog/checks/swe.json), [Pro](../catalog/checks/pro.json), [real parser commands](../catalog/checks/parse.json), [Pro parsers](../catalog/checks/pro-parse.json), [checkout](../catalog/checks/checkout.json) and [558 paths](../catalog/checks/repo-flow.json) | An empty report passes, a patch runs against the wrong commit, or an official repository has not passed its independent image check |
| 8. Interrupt, copy and recover | [Full scripted rehearsal](../catalog/checks/load.json) and [off-host round trip](../catalog/checks/replica.json) | A score loses its source head, an interrupted request disappears or a restored record changes |
| 9. Rebuild the batch and dashboard | [Eight complete fixture batches](../catalog/checks/review.json) and [projection](../catalog/checks/projection.json) | Duplicate shards, missing runs, unblinded packets or unresolved reviews |
| 10. Check launch capacity | [Placement](../catalog/checks/placement.json), [timelines](../catalog/checks/timeline.json), endpoint and native pilot receipts | No confirmed access, stable grader, capacity, independent replica or approval |

Passing the offline checks does not clear the last gate. Do not start a study batch on the strength of a synthetic answer.

## Repeat the public checks

Run from `atlas` with the [temporary output directory](../README.md#run-one-case-without-credentials). Use a clean destination for every execution.

```sh
python3 verify_load.py "$out/small" --scope one
python3 verify_load.py "$out/cells" --scope cells --shards 2 --workers 4
```

The optional full rehearsal uses several GiB of private disk, including the restored copies. The test below partitions records as if there were four workers. All processes run locally.

```sh
python3 verify_load.py "$out/load" --scope all --shards 4 --workers 12
python3 verify_review.py "$out/load" "$out/all-batches" --all
```

The second command removes one shard from an input list and duplicates one in another list. It leaves source files untouched. It also checks that the script cannot complete a human review.

## Bring your own benchmark snapshots

Use the upstream IDs in [study.json](../catalog/study.json). Separate Python environments are intentional. The [environment receipt](../catalog/checks/environment.json) records platform, selected package versions, code tree fingerprints and a separate digest for CAR mock data. The checks compare the versions used in this study. A changed upstream package needs independent revalidation.

Place the following items under a read-only directory referenced by `$inputs`. The directory labels below are local conventions. Do not upload this directory.

| Local item | Upstream source |
|---|---|
| `tau2-bench/data/tau2/domains/` | [τ² at c06b07d](https://github.com/sierra-research/tau2-bench/tree/c06b07dd7c4d4ec61ba6ff9bcdf0b15dd7ef36d4). Include Telecom and banking_knowledge, both combined and per-task files. Set the native loader to the same checkout. |
| `base_train.jsonl`, `base_test.jsonl` | [CAR Base data](https://huggingface.co/datasets/johanneskirmayr/car-bench-dataset/tree/1fcf24ad802c42e04a0d8fe05b5ca0d481a4e7af). Keep `mock_data` in a dedicated read-only directory referenced by `$mock`. Use [CAR code ce6dc9d](https://github.com/CAR-bench/car-bench/tree/ce6dc9d08f4ff81eb4c1a5c317aff25112ee950b) at `$car`. |
| `hil-bench/hil_bench/` and `tasks/sql_tasks/` | [HiL-Bench](https://github.com/hilbenchauthors/hil-bench/tree/c5a656e41b5c50917686f9df8e4c72152bf27ba9). Use `instances.json` or `instances_all_light.json` and individual task directories with SQLite, table descriptions and blocker registries. The loader selects 30 IDs and verifies every field after normalizing only directory prefixes. |
| `verified.parquet`, `dialogue.parquet` | [SWE-bench Verified](https://huggingface.co/datasets/princeton-nlp/SWE-bench_Verified/tree/c104f840cc67f8b6eec6f759ebc8b2693d585d4a) and [the matching dialogue dataset](https://huggingface.co/datasets/Brendan/SWE-Bench_Dialogue/tree/88f083e830d9cd48e19470aa887a9df2914d3547). Use the original shards without re-encoding. |
| `dialogue-templates/user_system_template.txt` and `swebench/harness/` | [Dialogue-SWEBench template](https://github.com/jlab-nlp/dialogue_swe_bench/tree/8adb0f4131374254a41769973a7b6016b277550a) and SWE-bench 4.1.0. The [`swe_eval`](../comtax/swe_eval.py) loader verifies the relevant harness source files. |
| `hard51.txt` and `pro-snapshot/` | [Pro V2](https://github.com/scaleapi/SWE-bench_Pro-os/tree/66f92766bba642462d4bbe5479e83f91f9211862/v2). Copy the HARD-51 ID file to `hard51.txt`. Materialize `hard51_ids.txt` and the selected task directories in `pro-snapshot/` using the [checksums](../catalog/pro-v2.sha256). |

The local Simple English skill is a separate protected input. The public [template](../catalog/prompts.json) contains a conspicuous placeholder for its Direct and Silent forms. Supply `COMTAX_STYLE_FILE` pointing to the exact skill body outside the checkout to use those two forms. [The lock](../catalog/style-lock.json) checks the body, length and materialized prompt digests. The full instructions are present on the owner's private site. The public fixture tests the route with the placeholder, and pilot or study dispatch refuses the placeholder. See [attribution and licenses](../../docs/sources.md) for Caveman and the original materials.

## Native checks by environment

Use a separate process and pinned dependencies for each group. The input, project and mock data directories are read-only. None of the commands below should require provider credentials.

```sh
# Source inventory and coding harness. Use Polars, Jinja2 and unidiff.
python3 verify_sources.py "$inputs"
python3 verify_bindings.py repo "$inputs"
python3 verify_swe.py "$inputs" 0 "$out/swe.json"
python3 verify_parsers.py "$inputs" "$out/parsers.json" --all
python3 verify_pro.py "$inputs/pro-snapshot" 0 "$out/pro.json"
python3 verify_pro_parsers.py "$inputs/pro-snapshot" 0 "$out/pro-parsers.json"
python3 verify_repo_flow.py "$inputs" "$out/repositories.sqlite" 0 "$out/repositories.json"
python3 verify_image_flow.py "$inputs" "$out/image-flow.json" --all

# Native tau2 package and the matching data directory.
python3 -m comtax.environment tau "$inputs/tau2-bench"
python3 verify_tau.py --native 0 "$out/native.json"
python3 verify_bindings.py tau "$inputs"
python3 verify_tau_flow.py "$out/telecom" --all
python3 verify_banking.py "$out/bank1.json" --all
python3 verify_banking.py "$out/bank2.json" --all
python3 verify_banking.py "$out/bank-compare.json" --compare "$out/bank1.json" "$out/bank2.json"

# CAR package, pinned mock data and Base splits.
python3 -m comtax.environment car "$car" --mock "$mock"
python3 verify_bindings.py car "$inputs" --mock "$mock"
python3 verify_car.py "$inputs" "$mock" 0 "$out/car.json"
python3 verify_car_flow.py "$inputs" "$mock" "$out/car.sqlite" 0 "$out/car-flow.json"

# SQL environment with pandas and Jinja2. Use a read-only database mount.
python3 -m comtax.environment sql "$inputs/hil-bench"
python3 verify_bindings.py sql "$inputs"
python3 verify_channels.py "$inputs" "$out/channels.json"
python3 verify_sql.py "$inputs" 0 "$out/sql.json"
python3 verify_sql_flow.py "$inputs" "$out/sql.sqlite" 0 "$out/sql-flow.json"

# Reopen the journals from all four adapter checks, read-only.
python3 verify_grades.py "$out/challenge.json" "$out/telecom.sqlite" \
    "$out/car.sqlite" "$out/sql.sqlite" "$out/repositories.sqlite"
```

The [cross-check](../catalog/checks/grades.json) verifies 900 recorded paths across ten settings. For each of 759 original solver grades we alter the verdict and terminal outcome together, the input fingerprint, or a link to supporting evidence. All 2,277 deliberate changes were rejected. The other 141 paths are derived edits and carry no independent grade. This checks internal consistency. A flawed upstream benchmark can still give a consistent grade.

The archive-only helpers check earlier material and require the original records. `verify_sources.py --archive` additionally checks byte-for-byte agreement with the two historical instance files when supplied after the input path. The portable check compares canonical records independently of their old paths. `verify_portability.py` exercises both sources.

### Rebuild customers and check the complete prompt matrix

Use the native τ² environment for the first three commands. The customer check constructs all 404 task–setting combinations twice with different solvers, prompts and repeats. It saves hashes only. To split it, run one unique output per `--shard COUNT INDEX` with zero-based indices and supply all outputs to `--collect`.

```sh
python3 verify_customers.py "$out/customer-pairs.json"
python3 verify_customers.py "$out/customer-summary.json" --collect "$out/customer-pairs.json"
python3 verify_persona_selection.py "$out/selection.json"
```

Run each group with its corresponding dependencies above. Use the same fresh output directory across them. In a public checkout without the optional private style text, append `--allow-placeholder` to all five matrix commands. The result will report `exact_prompts=false` and cannot replace the release check.

```sh
python3 verify_matrix.py "$out/combined" --group telecom
python3 verify_matrix.py "$out/combined" --group vehicle --root "$inputs" --mock "$mock"
python3 verify_matrix.py "$out/combined" --group data --root "$inputs"
python3 verify_matrix.py "$out/combined" --group issues --root "$inputs"
python3 verify_matrix.py "$out/combined" --collect
python3 verify_consistency.py "$out/drift.json" "$out"/combined/*.sqlite
python3 verify_activity.py "$out/activity" "$out/telecom.sqlite" \
    "$out/car.sqlite" "$out/sql.sqlite" "$out/repositories.sqlite"
```

The matrix repeats one task per setting across every registered combination. It exercises the actual request builders with simulated responses, including markers for returned reasoning, summaries and unsupported fields. It checks the routing of those markers. It cannot establish which fields an external endpoint exposes. Each repository task uses a scripted checkout. See the [provider protocol](worker.md) for the separate two-process test.

### Interpret the exceptions

- **Telecom.** The 154 cases reuse a prior subset. They include 140 picture-message and 14 mobile-data tasks. None pass on initial state alone. The revision applies six manual edits and one payment-policy edit. It is an intervention, with the published manual as the primary reference.
- **Banking.** The loader reads the individual tasks. Thirteen entries differ from the combined JSON, including three reference action changes. Report 87 database and nine action tasks. Retain task_005. Exclude task_102 from this cohort because it adds a natural-language assertion.
- **Search timing.** Two processes repeated a fixed search and grep for every selected account, rotating eight query terms. All 96 pairs matched in document content, scores and order. [Three pairs](../catalog/checks/banking.json) differed in the timing footer. The live worker preserves that text. Only a comparison of scripted runs isolates the final timing line, and only for the confirmed `KB_search` tool. Token-identical histories therefore require a separate frozen replay.
- **CAR.** Eight empty traces matched target state alone. Retain action and policy checks. Three training references reached the expected state but failed automatic policy evaluation. Additional lookups resolve base_26 and base_44. Preserving a tool batch resolves base_92. Leave the official task data unchanged. The upstream output-string component is unset. The offline policy responses are scripted.
- **SQL.** The judge returns a blocker ID. The adapter supplies the registered answer at most twice per blocker. A nonexistent key or malformed response is an incident. The native grader checks query results. The solver scaffold and tools are controlled by this study.
- **Coding.** The hard subset is the 45 matched issues labeled 1–4 hours or more than four hours. The 51 Pro problems are separate. Verified and Pro parser checks use simulated logs. A synthetic Git repair exercises fresh checkouts. These tests alone do not establish that any official issue image can grade a real patch. Verify the base outcome, a known correct change, a wrong or empty patch and all required tests before trusting an image.

## Qualify an actual issue

The [rehearsal](../catalog/checks/image-flow.json) uses scripted command output. It checks the control protocol on 96 issues covering 2,474 target tests and 8,992 regression tests. It confers no permission to run an image. The [checkout test](../catalog/checks/checkout.json) runs an actual repair on a tiny local repository. Only the verifier gets private, initially empty test and log directories.

On a separate authorized worker, prepare the original issue image locally under a nonroot UID, with a clean writable checkout and its dependencies available offline. Record its immutable image ID, upstream image digest and build instructions. Run both controls in separate containers. Use a new private output directory.

```sh
python3 verify_image.py "$inputs" verified "$issue" "$config" "$out/verified-check"
python3 verify_image.py "$inputs" pro "$pro_issue" "$pro_config" "$out/pro-check"
```

Each configuration is JSON matching `comtax.checkout.Config`. Provide only the operator's own local image ID, a task-specific `codex-…` prefix, the first of two available consecutive container numbers, checkout directory, nonroot numeric UID:GID, CPU count, memory in GiB and timeout in seconds. Use `/testbed` for Verified and the actual checkout root for Pro. Pro's task files request one CPU, four GiB and 3,000 seconds for each verifier. Its upstream grader allows network access. An offline result is a separate reproduction until equivalence has been established.

1. Run the tests on the original checkout. Require every target to fail and every specified regression test to pass.
2. Apply the pinned reference patch to a fresh checkout. Require all expected tests and independent scores to agree. Record the two distinct container identities and both private reports.
3. Verify the receipt against the exact task, base, source and image configuration. Each solver patch goes into a third clean evaluation container independent of its workspace. The solver never sees the control files.
4. An empty submission earns zero. An unappliable nonempty diff from the same image, missing dependencies, an incomplete report, disagreement or timeout requires investigation. Retain diagnostics and keep that attempt out of the task-success denominator until resolved.

Keep all control failures in the coverage report. For example, a case with a target already passing can fail this conservative check even if the upstream benchmark accepts it. A failed check leaves that problem unresolved. Do not replace it with a different issue after scoring.

### Verify what the agent can run

A successful reference patch only checks the evaluator. The solver uses a non-login shell, which can resolve a different Python interpreter. Compare both environments on the exact prepared image.

- [Restore the registered base](../align_verified.py) only when the exact task commit is the sole parent of a recognized setup change. The supported changes are a single setuptools pin, five reviewed Sphinx environment diffs, and two permission changes. The Django and SymPy images set executable permissions on 6,200 and 1,636 files respectively. The check verifies every blob and the full mode change list. Reject any other change. Derive a fresh image, then verify the clean registered commit and tree.
- The Sphinx images add `-rA` in `tox.ini` to print a status for each test. Restoring the registered tree removes this setting. Keep the identical reporting option through `PYTEST_ADDOPTS=-rA` in the derived image. Record it in the image receipt. The native test commands, selectors, parser and pass criteria stay fixed. A report missing a required test blocks the issue.
- [Prepare the shell](../prepare_testbed.py) on a separate local image. Check that Python and the repository's test runner in the agent shell match the activated environment. SymPy uses its own `bin/test`. Other supported images use pytest. Require a new checkout to match the same base and tree. Record the new content ID and retain both originals.
- Rerun the unchanged and reference controls against this exact image. Keep the original and derived images distinguishable in the provenance record.
- [Run a single offline trial](../ops/repo_pilot.py) with a real isolated checkout, a scripted sequence of tool calls and the native grader. For Astropy, `--test-loop` writes a disposable test outside the checkout. The test must fail, a README-only edit must make the same test pass, and the final submitted diff must fail the benchmark. Verify the command summaries and the ordering of the developer dialogue, edit and rerun on the restored journal.
- The controller receives only a validated job and an isolated environment. Only the relay accesses the provider. A fresh container grades the submitted diff. Exercise the complete paid pilot separately with the authorized mode. Neither pilot nor fixture contributes a study score.

The saved task selection and original prompts never change during these checks. A failure to qualify is an environment coverage gap. Log the image and reason, and retain the issue in the assignment inventory.
