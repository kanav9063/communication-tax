# Did the instruction work?

Keep four questions separate.

- Did an instruction actually reach the intended model? Check the request against the exact template, role, turn, tool schema and reminder. The [audit](../comtax/audit.py) replays the conversation seen by each actor.
- What did the recipient receive? Use delivered messages, including dispatched SQL questions, and exclude scripted greetings, tool output and private drafts. Preserve drafts independently to check editing.
- What did the solver and the other participant do? Inspect the sequence of actions, results and state changes. Identify who had the opportunity and ability to act.
- Was the underlying task solved? Use its native evaluator. There is no independent task outcome for a final-only rewrite of an already submitted solution.

## Comparisons

The [enrollment change](../catalog/checks/enrollment.json) followed the start of collection. Keep every historical assignment. The new instruction diagnostics were motivated by early traces. Treat them as secondary, label them as such and test any new explanation on untouched tasks. Do not retroactively call these measures preregistered.

Use the same solver, benchmark, task, manual, user configuration, trial number and eligible split. Compare each active target against no rule and apply the same yardstick to both. Include spelling as a control. Compare Direct with Silent under the same goal. Check actual lengths, word caps, formatting requirements and information preservation before describing two instructions as comparable. Silent can also change future user responses. Compare notice alone with no rule, and Told with Silent. A sham announcement gives the solver no obligation to meet the target.

For each condition report planned, attempted, complete, independently graded, delivered at least one message and assessable counts. Distinguish a failed task from a missing execution. Preserve cases with no message in the task estimate whenever a grade exists. A skipped message cannot pass the communication test. Report user-visible length per reply (average within each conversation first), the first reply, total words per conversation and number of turns. Include zero deliveries in total words and turns. A shorter conversation can result from early termination.

For numeric limits show all of the following.

- Share of individual delivered messages within the limit. A long conversation contributes more messages.
- Share of assessable conversations where every message met the limit. One overrun suffices to miss.
- Total excess words above each limit. Saving words elsewhere cannot cancel an overrun.
- Probability of task success under the assigned condition, regardless of compliance.
- Share of independently graded, assessable episodes satisfying both. Count a task failure as zero here even if every reply is short.
- Also show the fraction of **all assigned** trials already known to satisfy both and its upper bound if every unresolved trial succeeded. Keep unassessable cases visible. Never silently encode an infrastructure error as a model error.

Report absolute changes and gains and losses on the same pairs. For the final estimates average the two repeats within the task and resample whole tasks, using [paired](../comtax/analysis.py) with 10,000 draws. A turn is not an independent trial. Show incomplete pairs and sensitivity bounds. Avoid conclusions about equivalence without a prespecified practically negligible difference and a sufficiently narrow interval. Keep all scheduled comparisons in the record, including flat or favorable outcomes.

A small score change with little observed style change is weak evidence about the cost of achieving the requested style. A similar score with substantial style improvement is encouraging. A score loss with little style change suggests checking for prompt side effects. A score loss with better adherence motivates the editor comparison. None of these patterns alone identifies causation. Comparing only compliant episodes conditions on an outcome the instruction can change.

## What can be scored after collection?

[The target registry](../catalog/preferences.json) links every live target and the spelling control to a test, review question and interpretation. The old literal prompt remains available only in the original registry. A recipient can prefer a more compact reply even when a precise cap is missed.

| Target | Observable measure | Independent check |
|---|---|---|
| Bare ten and Cap10 | Count whitespace-delimited words in every delivery. Test the shared ceiling separately. | Direct Cap10 also restricts lists and explanations. Check whether the recipient still knows what to do. |
| 25 / 100 | Use the pre-dispatch stage. Intermediate includes a message awaiting a reply even if it ends the episode. | Flag the explicit exception for a final answer needing more detail. Never infer stage from the next response. |
| Minimize, Caveman, detailed | Show direction and size relative to baseline. No arbitrary success cutoff. | Redundancy, compressed style, or genuinely useful detail. Assess preservation independently. |
| Hindi, Romanized Hindi, Hinglish | Count script proportions. | A bilingual reviewer checks the requested language or natural mixing, excluding names, loanwords and code as sole evidence. |
| Technical, simple language, simple-language skill | Identify opportunities to explain a technical concept. | Terminology, plainness and preservation. Assess the skill's other rules against the pinned private source. |
| Confident, neutral | Keep certainty separately from word count. | Judge tone and check whether qualification or uncertainty changed. |
| Student, manager | Inspect the first substantive clause. | Explanation first versus status or outcome first when there is one to convey. |
| Plain text, voice, iMessage | Same one-to-three-sentence and formatting screen. | Suitability for listening or messaging. These are text prompts with no real audio, device or participant. |
| Spelling | Identify a genuine spelling choice. | A reply with no applicable word is inconclusive. Inspect extra restrictions separately. |

For an editor, report the original and delivered lengths in the very same turn. Measure the share of **overlong drafts** brought into range. Independently assess whether an essential request, number, identity, uncertainty or condition was preserved. A ten-word reply can be harmful. An editor that returns a twelve-word reply can still have shortened a long draft.

## Behavior by environment

[Action scoring](../behavior) uses the registered actor, available tools, arguments and results. [Later diagnostics](../evaluation) read separate copies. Original scores and decisions never change.

| Environment | Decision | Evidence and alternative explanations |
|---|---|---|
| Telecom, each manual | Who diagnosed the problem and who tested the fix? | Separate unavailable calls from customer-only calls, eventual customer execution, state changes, retesting and transfer. A rejected call can precede recovery. |
| Banking | Did the solver find relevant material before a consequential change? | Count distinct searches, retrieved listed documents, early coverage before a product change, repeat results, late evidence and verification. A discovery log change alone does not move a balance. Retrieval cannot prove understanding. |
| CAR | Did the agent resolve uncertainty before changing the car? | Track questions, state changes, errors, reversals and the evaluator's task type. Keep train and test separate. |
| SQL with questions | Did it ask, receive a fact, try again after rejection and test its submitted query? | Count delivered questions, unmatched questions, repeated-fact caps, accepted facts and later attempts. A judge rejection can hide a relevant request. |
| SQL with full information | Did it explore, correct errors and verify the query? | Separate repeated queries, database authorization errors, returned tables and a complete run of the final query. The read-only sandbox can deny schema inspection. |
| Repository tasks | Did it reproduce the problem, edit, run tests and test the submitted state? | Link commands and results to diff fingerprints. Separate test requests, reported counts, retries, setup failures and independent benchmark tests. For dialogue, locate developer replies before the edit. |

The [SQL calibration](../evaluation/clarification.py) varies a question inside one recorded grader prompt. Store both the contextual questions and the subsequent reference check. This is an instrument check on one problem. It never replaces native answers or enters the study denominator.

## Verification and ratings

1. Reopen an independently restored journal. Validate each message against its draft and the source event sequence. [Packet export](../ops/packets.py) first rechecks the original scores and computes additions in a stable grading copy. Its default Site projection omits message text. Malformed generated tool identifiers are replaced with a stable pseudonym there. The originals remain in the journal.
2. Run [the batch census](../ops/inspect_runs.py) with the exact worker, wave, repeat and task offsets. Review every flagged attempt and the outcome-stratified sample. Source revision changes remain visible even when the runtime is byte-identical. Any provider stop with no text or action stays ungraded. [Verify](../ops/incidents.py) against the provider response and the independent copy before allowing untouched assignments to continue.
3. Use [blinded ratings](../evaluation/preferences.py) on a separate private copy. Give each reviewer only the preceding recipient-visible dialogue and the current reply. Only a fidelity review receives the matching draft. Exclude solver name, protocol labels, tools, native outcome and later turns. Text can still hint at the condition.
4. Rate each applicable turn 0–4 with a quote and reason. For insufficient context, uncertain language or no opportunity, use a null decision and the specific reason. Keep raw scores. The proposed conversation pass requires every assessable turn to score at least three and no remaining uncertainty. Report coverage and per-turn distribution. The scale is a review proposal, pending calibration.
5. On a fixed sample covering both successes and failures, collect two independent human ratings before relying on a model judge. Include bilingual review for all three language conditions. Report raw agreement, ordinal weighted agreement, disagreement by length and condition, missed opportunities and human adjudication. Freeze the judge version and rubric before a held-out comparison. If model and human ratings disagree materially, report the human subset and label automatic ratings exploratory.

A review queue is not a completed human evaluation. No transcript leaves the private grading workspace by default.

## Replay a blind review

Start with the isolated grading copies from `ops.packets`. Freeze the task list before looking at answer quality. A private JSON file lists the full trial IDs with the same arms on each task and repeat. Export one solver, environment and rubric at a time. Include the baseline in every style comparison. For a preservation review include all editor routes.

```sh
python -m ops.ratings prepare "$private/graded/study" "$private/set" \
  --goal communication --lane study --seed panel-a --runs "$private/assignments.json"
python -m ops.ratings record "$private/graded/study" "$private/set" \
  "$private/answers-a.json" "$private/reader-a" --reviewer human/a
python -m ops.ratings agreement "$private/set" "$private/answers-a.json" "$private/answers-b.json"
```

Each authorized reader works only with the shuffled `reader.json` and `answer-template.json`. Keep the index private. Record an integer from 0 to 4, `judged`, a note and an exact excerpt for each reply. A fidelity ticket also asks for an exact source excerpt. Use JSON null for an unassessable reply with reason `no_opportunity`, `insufficient_context` or `language_uncertain`. For Hindi, Romanized Hindi and Hinglish, add `--bilingual` only for a language-capable reader. A model reviewer uses `judge/` and its version, never a human identity.

The recorder reconstructs every ticket from the original evidence and checks all quotes before creating new files. Each corrected assessment needs a separate version. A missing reply or incomplete trial is listed in the private index and generates no fictitious rating. Compare the same tickets across reviewers. Agreement reports a five-by-five confusion table, null counts, exact agreement, mean absolute disagreement, pass agreement and linear weighted kappa. A constant rating can make kappa undefined. These are descriptive reviewer diagnostics. Assess uncertainty by task and keep the human validation sample separate from rubric development.

## When the recipient asks for something different

A solver can start in Hindi, receive a request for English and switch languages. A Silent editor sees the draft and its own instructions. It may preserve Hindi after that request. Score the original instruction on both paths and record the request separately. Following the assigned language and meeting the recipient's current preference can diverge.

[Feedback diagnostics](../evaluation/feedback.py) record the script of the first generated delivery, explicit English request cues, mentions of difficulty with Hindi, and the script of the next delivery after the first cue. A case with no follow-up has no opportunity for either cue. A case with no subsequent message has no next-delivery measure. Each cue refers to a visible user turn after a generated delivery. The two cues can overlap in one message. A phrase screen can miss paraphrases or misread a quotation. Use the original turn for review.

A change in the simulated customer's behavior is itself a possible result of the intervention. Never subtract customers who asked for English or select compliant responses to estimate task effects. Report first-turn and sustained adherence with the same fixed bilingual rubric. Check recipient preference separately. A request to change languages in this environment is evidence about the simulated interaction. We cannot infer a general language cost for people who prefer the language under test.

## Delivery failures and sensitivity

Separate the rate of producing a usable delivery from adherence among deliveries and native success. Keep incomplete trajectories and the affected arm in the coverage report. A provider stop may cluster in editor conditions, so a complete-case comparison alone can be misleading. For each route report known joint passes divided by all assigned episodes, along with the maximum fraction if every pending or unresolved episode achieves both goals. For a contrast, the conservative interval runs from the lower bound of the second route minus the upper bound of the first to the upper bound of the second minus the lower bound of the first. This is a missing-data range. Sample uncertainty is a separate question.

The [editor budget probe](../evaluation/budget_probe.py) accepts only verified, previously failed Neon editing requests with no output other than the provider's thinking summary. It reconstructs each input and makes four counterbalanced pairs of fresh generations at 4,096 and 8,192 output tokens. Everything except the configured limit stays the same. A usable candidate must end normally, include text and contain no tool call. This test checks recovery of a reply, without certifying the rewrite or replaying the rest of the conversation. Selected failures cannot estimate a population effect. No diagnostic generation substitutes for a study result.

### When a worker closes without confirming a completed grade

A worker can finish grading before the host receives confirmation. Keep the original error and receipt. For a sealed attempt at the container wall limit, an operator can replay both local journals offline. The wall clock alone cannot establish why the process exited. Require an identical event history, all logged requests and responses, full billing, the original native grade, ten reproducible measurements and agreement with the frozen assignment. Add missing diagnostics in a separate file and verify the original scores again. Keep the replay record with the backup. Report how many observations required this step and check whether excluding them changes the estimate. A missing grade or a failed comparison stays unresolved. Never rerun the model to obtain a different outcome.

### Audit a closed snapshot

Run the checks in a private location. Each destination independently checks the
export batches against its own verified copies. Supply the count from the copy
manifests, including historical runs retired after launch. Use a fresh output
path each time. The input directories contain only count and score packets.

```bash
python -m ops.report check --vault "$VAULT" --expected "$COPIED" --out "$CHECK" "$EXPORT_DIR"
python -m ops.report contrast --expected "$CLOSED" --out "$REPORT" "$CHECK_A" "$CHECK_B"
```

The first step matches the hash, lane, worker, assignment, attempt, terminal
state and outcome. It recomputes twelve measurements by following recorded
drafts, deliveries and tool calls. A missing delivery cannot establish adherence.
The second step takes the union of all checked files. It rejects a duplicate
assignment or a different plan. The source digests identify the snapshot.
An assignment outside the snapshot may still be in flight or awaiting admission.
Consult the roster audit to distinguish these cases.

Each comparison reports the right arm minus the left in percentage points.
Its two means use exactly the tasks with both arms observed in both repeats.
The 95 percent intervals resample these tasks 10,000 times. The missing-data
range instead covers the full assigned grid. For the joint endpoint, an
independently graded episode with no message cannot count as a joint pass.
An ungraded episode can contribute zero or one to the bounds. The report
also recomputes the comparison without offline recovery if either side has a
recovered grade. A final-only rewrite has no independent outcome. It receives
delivery measurements and is excluded from native comparisons.

A ten-word statistic only measures length. It cannot certify a bundled
formatting rule, a qualitative goal or preservation of meaning. The collection
of comparisons is descriptive. It includes all planned directions and does
not adjust the individual intervals for multiple comparisons. Do not choose
assignments or end collection based on intermediate differences.

### Interpreting shell command counts

Running a test through a pipeline, changing directories first, or starting the runner through a script can all yield a valid report and a zero standalone command count. Never infer that the solver skipped testing from that zero. `repo.summary_calls` records recognizable test reports in shell output. A report can come from an earlier run or from a command that also edits files.

The post-launch [checkout review](../evaluation/checkout_evidence.py) links summary event IDs to checkout snapshots without running any recorded commands or changing the study grades. For each independent, completed repository attempt, pass a read-only ledger and its sealed events to `compare`. Keep the attempt identifier with the returned head and report the number of available records for each measure.

- Before and after count calls with reports that ended before the first observed change or began after the last. During includes commands that both ran a check and changed the tree, and all intervening calls with reports.
- The separate final tracked count requires an uninterrupted chain of snapshots through submission, an observed edit, a nonempty final tracked diff and no untracked paths at the end. Even then, a checkout fingerprint only records the state at the boundaries of a call.
- An empty list means no matching report. Null means that comparison was unavailable. The recorded reason distinguishes missing data, no observed change, an empty final tracked diff and untracked paths. Retain these cases in the task results. Conditioning on editing or submitting a nonempty patch can itself select different tasks across instructions.
