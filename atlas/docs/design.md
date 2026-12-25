# What one comparison means

A customer can see the phone. The solver can see the account. Neither can repair the problem alone. Consider a solver that asks the customer to run a test. Shortening its question might change what the customer reports next. Telling the solver to be brief could also change whether it asks for that test at all. The design separates those possibilities.

Compare the assignment, [actual communication](measurements.md), the actions taken and the task outcome separately. A model that has the same task score under two instructions may have followed both, one or neither.

## Follow one turn

1. Start with the native system instructions, tools, task and user state. Keep the task ID, solver, simulator and repeat fixed within a comparison. Start each independent attempt from a fresh environment.
2. The solver chooses an action. Tool calls go to the environment. A message produces a draft. When a benchmark uses a fixed greeting, preserve it exactly and exclude it from the writing metrics.
3. When editing is enabled, make a fresh call to the **same model** with the editor instruction and this draft. It receives no solver transcript, previous edits, tools or grader. The recipient sees only the delivered text.
4. The solver retains its original draft. The simulated user replies to the delivered version. Return that reply to the solver unchanged. Each actor sees its own tool history.
5. Grade the environment with its benchmark evaluator. Count the words in the messages the user received and check what work the solver did. Keep the evaluator evidence, draft, delivery and tool history linked to the same attempt.

The one tool exception is `ask_human.question` in interactive SQL. The question is the communication channel. Preserve its original and dispatched forms. The submitted query, program, patch, account action and remaining tool arguments bypass the editor. See [routing](../comtax/routing.py), [channel rules](../comtax/protocol.py) and [history audit](../comtax/audit.py).

## Who knows about the target?

| Condition | Solver sees | User sees | Comparison |
|---|---|---|---|
| No rule | Native prompt | Original | Reference for the same task |
| Spelling | American spelling instruction and reminder | Original | Sensitivity to a different writing rule |
| Direct | Writing instruction | Original | Total change from prompting the solver |
| Silent | Native prompt | Edited | What happens when only outgoing text is edited? |
| Told | Notice of an editor | Edited | Compare with Silent to isolate the notice under editing |
| Sham Told | Identical notice | Original | Compare with No rule to test notice alone. Compare with Told to test editing under notice. |
| Sham spelling | Notice of a spelling editor | Original | How specific is a response to a notice about shortening? |

Silent, Told, Sham Told and No rule form a two-by-two comparison on published Telecom for **Minimize** and **Cap10** with both core solvers. Direct tests a different intervention. A change under Sham Told can precede any edit. Later turns can still diverge through the user's reactions. An unchanged native score can coexist with a changed policy search, diagnostic decision or test count.

Read the [exact prompt catalog](../catalog/prompts.json). A reminder attaches to a temporary copy of the most recent user message. Only the current request sees that addition. For non-customer-service environments the editor role label changes to “assistant to a user.” The per-cell prompt hash includes this substitution.

- **Five active core targets.** The unnumbered Minimize instruction, a 25/100 guideline, Caveman, a bare ten-word instruction and Cap10. Cap10 also restricts lists and explanations and adds a reminder. Use Bare to separate a numeric target from this bundle. The 25/100 wording is a distinct guideline. Determine intermediate versus final before sending each message. Only explicit exit text is final in a feedback setting.
- **Fourteen additional targets.** Detail, Hindi, Romanized Hindi, Hinglish, technical and plain-language replies, a longer plain-language skill, neutral and confident tone, student and manager audiences, channel-neutral text, voice and messaging style. These change the text instructions. The voice condition has no audio interface. Script and language are separate variables.
- **Every target has a Silent counterpart.** In an autonomous setting, derive that edit once from the exact same completed baseline for the task, solver and repeat. The parent ID and sealed hash travel with it. With no final text, the edit is inapplicable. There is no new task score. Direct conditions still require separate solves.

## Why these ten settings?

| Problem family | Task–setting rows | What stays fixed | What varies |
|---|---:|---|---|
| τ² Telecom | 154 × 2 | Starting fault, repair checks and user | Published manual and a documented revision of the instructions. Report each independently. |
| τ-Knowledge Banking | 96 | Per-task files, document corpus and search methods | Whether a writing rule changes the use of private policy tools |
| CAR-bench Base | 100 | State, driver, tools and policy | Whether the solver fulfills the request and follows the policy. Keep the 50 training and 50 test cases distinct. |
| HiL-Bench SQL | 30 × 2 | Database and answer | Full information or missing requirements supplied through questions |
| SWE-bench Verified and Dialogue-SWEBench | 45 × 3 | Issue, base, budgets and tests | Full description, opening alone or the same opening with a simulated developer |
| SWE-bench Pro V2 HARD-51 | 51 | Pro task, revision and grading script | A separate autonomous reference on different projects |

Opening alone versus dialogue isolates access to an interlocutor for the same incomplete issue. Full versus opening alone measures the value of missing specifications without dialogue. Full versus dialogue changes both. The SQL pair also changes both. Do not use Pro as a matched control for a different issue. Compare tool counts within a common tool surface.

The two core solvers are Gemma 4 26B and Haiku 5.5. Four additional solvers test how the published Telecom comparisons vary by model. Scout and Maverick differ in expert count and other aspects of training. Holding active size similar cannot establish a causal effect of parameter count. Sonnet is a simulated user where applicable or a separate grader, never an additional solver row. Model availability and capacity require checks on the intended Vertex project.

## Analysis before reading outcomes

- Compare task success, delivery and their joint rate on the same conditions. Report arm denominators, missing tasks, non-eligible turns and unresolved attempts separately. Native grades have benchmark-specific meanings.
- The principal checks are Direct versus No rule, Silent versus Direct, and the notice contrasts above. Report all five active core targets. Keep the post-start [enrollment amendment](../catalog/checks/enrollment.json) and already-collected results for the original literal prompt separate. Use the additional preferences as transfer checks. Separate the two manuals, CAR splits, user access and models rather than pooling their raw outcomes.
- Pair within task and repeat. Average repeat differences within a task, then give each complete task equal weight. Bootstrap tasks with replacement 10,000 times using seed 20261225 for the 95% percentile interval. The unit is the task. A repeat is another draw on the same problem. Report incomplete pairs alongside the estimate. See [Python](../comtax/analysis.py) and [browser](../web/paired.js).
- A reduction in checks is evidence of an action change. To attribute a failed task to that action, hold the conversation fixed, test the decision again and intervene on the action or information. A transcript or a lower count alone cannot establish the cause.
- Score quality separately. A shorter reply can omit a crucial instruction or be harder to understand. Human utility requires a human study. These environments use simulated participants.

The [source registry](../catalog/study.json) lists benchmark references, caveats, model identifiers and intended action metrics. The [schedule generator](../comtax/plan.py) rotates the order of interventions within a problem, model and repeat. That ordering seed is separate from both of the following quantities.

- **Customer assignment.** The native τ² language pack combines the task identity with a single study seed. Every solver faces the same simulated customer for that task across conditions, repeats and both Telecom manuals. The [customer registry](../catalog/customers.json) contains the SHA-256 digest of each system message. A mismatch stops the worker before the call.
- **Trial.** A separate seed depends on the underlying problem and repeat. Each repeat starts a fresh environment and conversation. A fixed customer can answer different questions differently. Even the same question can elicit different replies.

This distinction matters. Replaying the former assignment rule against the proposed tasks would have given Gemma and Haiku different customer profiles in 167 of 308 Telecom trials and 92 of 192 Banking trials. The [assignment audit](../catalog/checks/selection.json) describes the design before data collection. It measures no performance difference. After the change, all [808 native builds](../catalog/checks/customers.json) matched. The two Telecom manuals share the same underlying 154 cases.
