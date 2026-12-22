# Evaluation log and protocol

## Role benchmark

`/role benchmark plan` previews the frozen default selections and remaining request count. `/role benchmark` asks for included-use and no-overage confirmation, then runs `pi-bench role-suite` against that exact plan. `/role benchmark results` shows the latest summary. The default report is `~/.local/state/pi-harness/benchmarks/latest.md` (respects `XDG_STATE_HOME`), with per-configuration, numbered Markdown copies, trial IDs, model, effort, status, seconds and reported tokens. Raw submissions stay in the private SQLite ledger. Reports update after each trial, including interruptions.

The script fixes order, role prompts, task revisions, grading and one attempt per slot. Six JSON qualification tasks, two upstream coding tasks, one mutation-based Tester and three document-only SWE-Lancer Manager tasks: **at most 12 one-shot requests**, not 12 agent runs. No tools or model judge. Current defaults select Scout, Reviewer, Lead, Architect, Engineer and Tester. No inference for General, Researcher or frontend roles. Browser jobs require a separate reviewed snapshot; MCP, long-context, cross-family and delegation experiments are separate protocols. Scores are not evidence about live worker coordination or UI quality.

The same setup resumes unfinished work; an interrupted claim pauses the run, never retries. Inspect `pi-bench report` before acknowledging a claim. `/role benchmark again` explicitly requests a fresh repetition after the previous screen is resolved. Changing configuration or build can create new IDs. The plan digest binds the reviewed settings and claim states. The script preflights all pending providers before spending and stops at a reported Claude window ≥75%; missing telemetry is not a billing safeguard. Stochastic responses, timing and provider availability are not reproducible. Scripted checks do not establish live 5.6 performance.

## 2026-12-21: matched upstream reviews (paused)

**10 completed, two interrupted, 24 unattempted.** Three high-effort single-turn reviewers per target: GPT-6.2 Sol via Pi, Claude Opus 5.5 and Sonnet 5.5 via Claude Code. Independent contexts, identical user evidence, no tools. The prompt asks for an accept/reject decision on resulting behavior and up to two concrete counterexamples. Score content separately from JSON framing (five of the first ten responses used a Markdown fence). No additional model judge. System prompts, caching and token accounting differ across runtimes.

Six public repair commits, each paired with its first parent. Each candidate was presented as a cumulative diff of relevant files from a common base plus post-change excerpts and an explicit behavioral contract. Reviewers did not receive the commit IDs, labels, paired result or test outcomes. Order shuffled by issue, counterparts in separate blocks, reviewer order balanced within each block. Hidden tests executed isolated source archives on Python 3.13 with no network. All six discriminated parent from repair before review. These are **six related pairs**, not twelve independent issues. The two routing cases also share code. Public histories may have been seen in training.

| Scope | Diff base | Parent | Repair |
| --- | --- | --- | --- |
| Click: missing values inside callbacks | `6a1c0d0` | `ea70da4` | [437e1e3](https://github.com/pallets/click/commit/437e1e3295c7ec979fc1bf285bb402ca20d847e7) |
| Click: parameter source during conversion | `c943271` | `4b24a6c` | [7d05a59](https://github.com/pallets/click/commit/7d05a59b9d46a415d85937630d1d812cf477f60a) |
| Packaging: diagnostics on includes in malformed groups | `6973aaf` | `bddb690` | [31b2d01](https://github.com/pypa/packaging/commit/31b2d0131910196c9ef494a6ce2d0b12354efad6) |
| Packaging: exact prerelease requests inside broader intervals | `713d0d7` | `15d3516` | [cd91074](https://github.com/pypa/packaging/commit/cd91074b050056e2013c08611370abb4138165e7) |
| Werkzeug: slash redirects with a path converter | `e5a4321` | `8a782e7` | [a80dc5e](https://github.com/pallets/werkzeug/commit/a80dc5e9398572366061721b8b0cb2307860ce34) |
| Werkzeug: argument binding with converter subgroups | `e5a4321` | `fae889d` | [f01c6cd](https://github.com/pallets/werkzeug/commit/f01c6cd528b147cf2654cee534ba414c542593e6) |

**Partial observations, not a ranking.** All three reviewers caught both defects in the two fully reviewed defective candidates (argument binding and prerelease filtering). Replaying their examples confirmed the mechanisms. On the repaired diagnostic collector, Sol incorrectly predicted a raw syntax exception; execution returned all three diagnostics. Both Claude reviewers passed it. On the Click source repair, Sol found an additional real issue: an unselected string switch converted the selected integer `1` to `'1'`. Reproduced on parent and repair, not on the common base. Count the targeted repair as passing its probe, but do not count this finding as a false alarm. A repaired revision is not necessarily a clean control.

Sonnet timed out on the Click source repair, stopping the batch. After approval, the next scheduled Opus review of that repair also timed out. Opus started a response but had no recorded progress at the 150-second cutoff. No retry of either request and no further submissions. Known reported tokens: Sol 28,798, Opus 36,580, Sonnet 37,628; interrupted usage unknown. No quota conversion or model routing change. Neither timeout is a review verdict. Do not infer a unique catch on Click without the other reviewers.

## 2026-12-21: cross-family reviewer pilot

**RUN, 44 live single turns.** Four small Python tasks (weighted TTL/LRU cache, dependency batches with cycles and cached nodes, revised reservation intervals, escaped path globs). Each writer independently implemented all four at medium effort. At high effort two fresh Sol sessions and one fresh Sonnet session independently reviewed each of those eight outputs and four separately written controls, one per task. Identical task and candidate text within each triple, no author labels or previous results; shuffled triples and rotating reviewer order. No tools, retries or fallback. Sol was `openai/gpt-6.2-sol` via Pi OAuth, Sonnet was `claude-sonnet-5-5` via first-party Claude Code. Different system prompts, runtimes and token accounting: not a model-only comparison or qualification of native Sonnet workers. This was a private calibration driver, not a new live CLI. Raw responses stay in private SQLite.

No model judge. The harness's networkless execution sandbox compared candidates with separate reference functions on 552 cache, 601 graph, 602 interval and 452 glob cases. Seeded controls failed 132 cache cases (oversized replacement), 336 interval cases (revision tie) and 34 glob cases (trailing backslash). The graph control passed. Sol delivered four passing implementations. Sonnet delivered three and a glob submission containing non-code prose that failed to parse. Removing that prefix passed all 452 cases as a diagnostic only; **unmodified** source went to reviewers. These finite checks are not proofs of correctness.

| Reviewer | Sol drafts | Sonnet drafts | Controls | False positives | Median seconds | Reported tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Sol A | 4/4 | 4/4 | 4/4 | 0/8 | 5.97 | 13,292 |
| Sol B | 4/4 | 4/4 | 4/4 | 0/8 | 6.57 | 13,260 |
| Sonnet | 4/4 | 3/4 | 4/4 | 0/8 | 4.01 | 41,449 |

All three caught the three seeded defects with executable counterexamples. Only the two Sol reviews flagged the invalid Python. Neither adding a second Sol nor adding Sonnet to Sol found a unique true defect. The single disagreement is a format failure that a parser could catch, not evidence of family bias. There were **no observed natural logic defects** in the generated implementations, so this pilot cannot establish equivalence, an author-family effect, or performance on large diffs.

Across writing and review: Sol 28 requests / 30,335 reported tokens; Sonnet 16 / 54,053, including cache traffic. Total 252.58 seconds summed across calls including local overhead. Replacing Sol B with Sonnet would shift 12 of 24 review requests off OpenAI while retaining the same verified coverage here. This is request distribution, not a percentage of subscription quota saved. Keep one primary reviewer and executable checks. Consider using Sonnet for routine review of Sol output to conserve OpenAI capacity on projects approved for both providers. No quality case for a mandatory second reviewer on every change. Recheck on naturally defective repository patches before automating routing.

## 2026-12-21: first-prompt routing

**RUN** 30 sequential [Gemini Decision 2](https://ai.google.dev/gemini-api/docs/decisions) requests through Pi 1.10.0’s in-memory model registry and the harness’s direct Google adapter. One text-only choice among nine roles plus `clarify`, no tool calls, chat inference or retries. Labels fixed before requests. Each row counts an appropriate clarification as correct. The first six cases were repeated with the revised question, not independent observations. The other 18 ran only with the revision. This tests classification, not the work a selected agent performs.

| Question and sample | Correct | Unnecessary pickers | Wrong automatic roles | Input tokens | Median API ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original (`d087027`), six diagnostic cases | 4/6 | 2 | 0 | 1,802 | 215 |
| Revised, development (same six plus eight) | 14/14 | 0 | 0 | 5,082 | 200 |
| Revised, ten held back until after cutoff selection | 10/10 | 0 | 0 | 3,662 | 206 |

The original question confused missing implementation requirements with missing routing information. A brief frontend intent scored 56.4% Frontend versus 36.0% Clarify. A dashboard request ranked Clarify first (46.9% versus 35.3% Frontend), so relaxing the cutoff alone could not fix both. The revision asks which specialist should take the next turn, allowing that specialist to clarify requirements. Both routed to Frontend (96.7% and 94.9%); two dashboard **API** requests stayed Engineer. Three intentionally vague requests across development and holdout still required a picker.

Kept the existing 0.80 confidence threshold and 0.60 probability floor. Gemini’s choice confidence equals the winning probability. On the revised development set, cutoffs from 0.60 through 0.85 tested identically; 0.90 caused one extra picker, 0.95 four. No evidence to relax the cutoff or claim it is optimal. The lowest revised winning probability was 88.0%; ambiguous boundaries and robustness to malicious inputs remain untested. All 30 returned HTTP 200. Total 10,546 reported input tokens, zero output, about **$0.00105** at $0.10/M input (estimate, not an invoice). Median 208 ms, nearest-rank p95 275 ms, excluding Pi startup and local policy checks. Replaying all 30 distributions offline verified the diagnostic changes did not alter outcomes. No live OpenAI comparison. Small, hand-labeled, single-language calibration; the held-back set is not external validation.

### Follow-up: split specialist votes

A real multi-part audit request ranked Orchestrator first at 63.9%, Engineer second at 15.4% (206 ms), but the original gate deferred. One clarification selected Orchestrator. The updated gate also accepts a specialist at ≥60% confidence and ≥60% winning probability if it leads by at least 30 percentage points and the runner-up is another specialist. General and Clarify do not get promoted. The existing ≥80% confidence path is unchanged.

**Offline only:** replaying the 30 recorded distributions through the updated decision function changed no outcomes (4/6 original, 14/14 revised development, 10/10 revised holdout). A scripted Pi test uses the two observed audit scores with a synthetic tail, plus ambiguous and low-confidence controls. The new path is motivated by one field observation, not independently calibrated. No additional paid classification requests.

## 2026-12-20: calibration, not a ranking

**RUN** Four actual `openai/gpt-6.2-sol` medium one-shot trials via Pi OAuth, two paired tasks with the same input and verifier within each pair. No other inferencing agent was involved in grading. The intervention is the 5.4.0 Ponytail **skill text**, not its extension hooks.

| Trial | Variant | Result | Uncached input | Cache read/write | Output | Pi seconds | Script bytes |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| aaecbe309055ee0b8d17 | JSONL baseline | pass | 801 | 0/0 | 406 | 9.57 | 1169 |
| efda6cc7d8a3e5f351dc | JSONL + Ponytail | pass | 1601 | 0/0 | 430 | 10.03 | 1109 |
| 6cbf7be3b8ee3dee98ad | Changelog baseline | pass | 1292 | 0/0 | 1858 | 38.42 | 4847 |
| 95a3cf3f9a6a8f27088b | Changelog + Ponytail | pass | 2094 | 0/0 | 2355 | 48.72 | 4806 |

The second JSONL batch skipped the completed first claim. No Claude trial. Both fixed-order pairs passed. Total reported tokens: 4,357 baseline, 6,480 with the prompt (10,837 overall; not an invoice or subscription percentage). These are two easy-to-grade tasks without tools. No general quality inference; leave Ponytail opt-in.

**RUN** Nix tests with the real Pi process and scripted local responses, without model calls:

- Nicobailon 0.90.0 and Tintin 0.27.0 both ran a distinct read-only child, read the fixture, and returned the marker to the parent. Nicobailon added `contact_supervisor` by default; its `intercomBridge.mode = off` was necessary for the exact tool set.
- Both ran a nested frontend → User simulation, denied the unrelated worker, and returned the observer marker. The endpoint checked the observer's tools and absence of parent, project and implementation canaries. No browser or usability inference involved. For no tools, use empty `tools:` in Nicobailon, `tools: none` in Tintin.
- An RPC host sent `/subagents-steer <run-id> OWNER_UPDATE` to a running Nicobailon background child. The worker model request contained the marker without a parent-model relay. This is a reason to pilot Nicobailon, not a failed Tintin test. Tintin's direct mentions are TUI-only; no Herdr or TUI test here.
- Pyright via `pi-lsp` resolved a real reference across two Python files. Builtin codemode executed a script. Pinned Modern Web Guidance returned local search and retrieval results. Permission System rejected a denied read, allowed a permitted command and declined an ask without a UI. These are functional controls, not proof of containment.
- Intercom 0.19.0's broker/client delivered messages both ways, excluded another job from the roster and delivery by ID, rejected an ambiguous name, and queued a message for a disconnected target. Require live receipts; `delivered` alone includes queued mail. Scope is routing, not OS security. No live Herdr or owner session involved.

**RUN** In the two-child Nicobailon test, a busy background backend automatically refused the frontend's Intercom `ask`. No question reached the backend model, although the sender received a reply. Do not use this path for headless siblings. A separate three-turn `pi-bench pair` test with two persistent Pi RPC processes delivered the question and answer without lead inference, preserved the frontend's history, excluded the backend-only marker and stopped on cancellation. Job, expiry, sequence and recipient checks were exercised separately. These tests use scripted models, not production workers.

### Model access and role checks

**RUN** Synthetic `qualification.json` exact-output controls with real Pi OAuth, no tools. Mini was listed but neither Scout attempt completed; the second returned an unsupported-model error. No reliable consumption for those two requests. Luna was selected explicitly and now replaces Mini. Model catalog presence is not evidence of account access.

| Role | Model / requested effort | Controls | Result | Reported tokens |
| --- | --- | --- | --- | ---: |
| Scout | Luna / low | reachable and unreachable paths | 2/2 | 1,307 |
| Reviewer | Sol / high | defective and clean snippets | 2/2 | 1,237 |
| Lead | Astra / high | dependency ordering | 1/1 | 669 |
| Architect | Astra / high | contract selection | 1/1 | 659 |

These check formatting and basic role suitability, not actual project performance or multi-agent coordination. No retries counted as successes. There is no evidence here for cross-model relative quality.

### Independent test writing

**RUN** The Tester protocol (now `pi-bench compare tester --execute 1`) gave Sol (medium) the pinned monorepo specification and a request for black-box pytest tests. No implementation, prior conversation, oracle, mutants or grader appeared in its input. Trial `dd66eb94b0f8494ce435` used 1,343 input + 2,915 output tokens (no cache), 59.53 seconds. It passed the upstream reference and caught all five local regressions in patch version, feature precedence, transitive updates, dependency heading and release notes. Upstream pytest caught all five too. A trivial passing suite and an always-failing one were rejected. This is a local mutation test based on TBLite, not an official task score.

**RUN** Both saved Engineer submissions passed the independent suite as well as upstream. Re-evaluate locally without inference or modifying the original outcomes:

```sh
pi-bench crosscheck dd66eb94b0f8494ce435 6cbf7be3b8ee3dee98ad 95a3cf3f9a6a8f27088b
```

IDs are local; use `pi-bench report` to select runs. The grader requalifies the tests, runs each candidate in disposable sandboxes and reports both outcomes. Same base model in different roles is context separation, not independent model diversity. Tests and candidates run together in the sandbox, so this is useful for regression evidence, not adversarial scoring.

### Research and evidence isolation

**RUN** `pi-web-access` 0.49.0 ran in a Nix check with a local mock SearXNG provider, a one-entry search allowlist, retrieval-only mode and only `web_search` exposed alongside inspection tools. The normal query reached the mock once; requests for Exa and OpenAI did not produce another mock request. This is not proof of general network isolation: the search allowlist doesn't govern page fetches. Keep it out of production until a transport policy is in place.

**RUN** The evidence check (now `pi-bench check evidence`) used Pi's native MCP and the pinned filesystem server in its own bubblewrap network and mount namespaces. Pi's three scripted requests exposed exactly `list_directory` and `read_text_file` for that server. The marker appeared only after the read; the agent instruction canary remained absent. This is a read-only test of a synthetic snapshot, not a browser result or containment of interactive Pi itself.

### Blind checklist review with tool calls

**RUN** Three independent Sol / high trials made one read each, then returned a JSON checklist. The MCP server received only `changelog_gen.py`; no tests, original version, label or engineer context. Upstream pytest confirmed that the reference passed and each mutant failed. The checklist labels are local seeded changes, not an upstream review benchmark. Each trial requires explicit selection and a limit of one, e.g. `pi-bench compare review --task review-c1 --execute 1`. The runner checks Pi's streamed events, requests termination on unexpected extra work and enforces a wall deadline. This is not a provider-side spend cap.

| ID | Case | Seed | Result | Reported tokens | Seconds |
| --- | --- | --- | --- | ---: | ---: |
| bb4c0f32fc5da82dc6a4 | c1 | transitive propagation | fail: selected all five labels | 3,838 | 8.24 |
| 2244a2f8ffba9ef42288 | c2 | unchanged reference | pass: no findings | 3,821 | 9.65 |
| b0a22cd6b934a55a8785 | c3 | feature priority | pass: correct label only | 3,783 | 11.41 |

2/3 exact. Both seeded labels identified, but four extra labels on one case. A single mutation can have downstream effects, so these are extra labels relative to the seed rather than four separately adjudicated false claims. This screen does not qualify autonomous review. No retries or changes to grades. Avoid using any of these seen tasks as final holdouts.

### SWE-Lancer Manager decision calibration

**RUN** Document-only adaptation of [OpenAI SWE-Lancer](https://github.com/openai/preparedness/tree/b78dab1da774a6456b1ed9c48c9ff194ee3ff36d/project/swelancer) (MIT). Three public Diamond cases selected by topic and length before inspecting outcomes. A pinned Nix build extracts only title, issue description and proposals for the prompt. The grader separately compares the integer `selected_proposal_id` against `manager_data.game.correct_proposal.id`, following upstream `swelancer/eval.py`, but rejects extra fields and non-integers. No repository, Docker monolith, tools, image fetching, child agents, payment, judge inference or retries. Not an upstream leaderboard result.

| Case | Choices | Trial | Astra high | Reported tokens | Seconds |
| --- | ---: | --- | --- | ---: | ---: |
| 24366-manager-0 | 3 | d3e9dd3982672c166cdf | mismatch | 2,474 | 8.18 |
| 24393-manager-0 | 5 | 11b2876d4d32e0589700 | match | 2,640 | 10.98 |
| 42939-manager-0 | 5 | 54db33d3738bf595ac37 | mismatch | 3,711 | 6.94 |

One of three matched the historical choice. This tests proposal selection with only the documents, **not** orchestration or whether the alternative would have worked. No flagship ranking. Keep these cases out of confirmation. The generic paired runner still blocks Fable; use only the separate single-request calibration below.

### Fable 5.2 high: Claude Code vs Pi bridge

**RUN**, same task text, historical choice and high effort as above. Claude Code 2.1.353, bridge 0.13.3. Standalone `claude -p` uses its own system prompt. Pi includes its Orchestrator instructions. Both routes disable tools, user customizations and persistence. This is **not** a comparison of full interactive products or their teams.

| Manager task | Standalone Claude Code | Pi via bridge |
| --- | --- | --- |
| 24366 | match, 7,422 tokens / 12.49 s | interrupted, usage unknown |
| 24393 | match, 6,716 / 2.61 s | match, 7,817 / 6.23 s |
| 42939 | match, 8,940 / 5.09 s | match, 9,728 / 6.28 s |

An early adapter dropped the fresh session UUID. Reproduced with a fake SDK child, fixed and moved on without repeating that trial. Two matched completions do not establish a winner. The bridge used more reported tokens and time on both. Cache state, startup costs and instructions differ. Count Claude usage once: Pi and the CLI reported the same totals. A missing claim is **not** zero spend.

```sh
pi-bench compare lead --task 24393-manager-0 --model fable --claude-route stock
pi-bench compare lead --task 24393-manager-0 --model fable --claude-route bridge
```

Previews only. The operator must verify [included plan usage](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan), [Fable eligibility](https://support.claude.com/en/articles/15424964-claude-fable-models-on-your-plan), available windows and **disabled paid overage/credits** before adding `--execute 1 --confirm-no-overage`. The flag is an attestation, not a billing switch. This narrow route requires the operator's existing first-party Max/Ultra login and CLI at `~/.local/bin/claude`. It checks account type and version, strips inherited provider configuration, launches one high-effort turn, rejects unexpected model or tool surfaces and does not automatically repeat a claim. It cannot see all account usage or guarantee a provider-side spending limit. `windows` only contains recognized numeric readings from the SDK; missing windows are unknown. Ordinary checks use a fake child only.

### Fable high: matched changelog implementation and independent tests

The explicit single-turn routes also support **only** the changelog Engineer and Tester tasks below, with the same plan requirements, no tools and an isolated offline grader. The examples are previews; do not add execution flags without verifying the account. Switching from `stock` to `bridge` changes the system prompt and launcher, not the task, model or requested effort.

```sh
pi-bench compare engineer --task monorepo-changelog-cli --model fable --effort high --claude-route stock
pi-bench compare tester --task changelog-regression-tests --model fable --effort high --claude-route bridge
```

**RUN** Both implementations passed the upstream task. Both failed the **previously saved** independently generated Sol regression suite. The suite was written before the Fable trials and had already passed the reference and rejected all five seeded regressions. An attempted Pi/Fable Tester trial timed out after 150 seconds (usage unknown). The breaker stopped both routes. That interruption is not a model answer. The separately authorized progress-aware measurement below has no stock Tester pair.

**Timeout follow-up (offline).** The old runner saved the bridge receipt only on completion. There is no evidence distinguishing startup delay, a long generation and a stall for the interrupted Tester. Both calibration routes now sample at 120 s and check at 150 s, then at 30 s intervals up to 300 s. Only additional text or thinking deltas extend the same in-flight turn. A keepalive alone cannot extend it; no new prompt, process, retry or provider fallback. The bridge checkpoints phase flags, delta counts and recognized usage windows, never partial content. Only a validated result supplies token usage. An interrupted claim still blocks both routes; acknowledging a claim does not authorize replaying that arm.

**RUN:** actual Pi/bridge with the Tester prompt, scripted Claude child and scaled 2/4/6/8-second boundaries. A streaming reply completed at 5.33 s; a child stalled after message start stopped at 4.02 s with `no_progress` and no invented token count. [Regression tests](../tests/test_fable.py) also cover both routes' deadlines, finalization, hard stop and shared breaker. This is not a new Fable inference or proof of the original cause.

**RUN, fresh Pi/Fable Tester, progress-aware protocol.** After reviewing the old timeout, one explicitly authorized high-effort trial (`022d64996cc0ba29ca57`) completed in **279.29 s**: 3,179 content deltas, 35,543 reported tokens (2 input, 658 cache read, 4,911 cache write, 29,972 output), matching Pi and CLI totals counted once. It passed the reference and killed **5/5** seeded mutants. The old fixed deadline would have interrupted this generation. This does not establish what happened on the previous attempt. `--requalify-timeout ID` selects a distinct one-use bridge Tester protocol only for a reviewed legacy timeout with matching prompt profile, revision and task. It still requires explicit execution and no-overage confirmation. No automatic retries or standalone follow-up.

**Offline crosscheck:** The new suite accepted all four implementations below, including both Fable programs that incorrectly bumped major on a subject-only marker. The earlier Sol suite caught those two failures and also killed 5/5 mutants (4,258 tokens, 59.53 s). Keep Sol medium as the default Tester on current evidence. This is one shared task, not a general model ranking.

| Changelog implementation | Upstream | Sol suite | Reported tokens | Seconds |
| --- | --- | --- | ---: | ---: |
| Standalone Fable high | pass | fail | 11,913 | 66.74 |
| Pi/Fable high | pass | fail | 12,194 | 62.82 |
| Pi/Sol medium, earlier baseline | pass | pass | 3,150 | 38.42 |
| Pi/Sol medium, earlier Ponytail | pass | pass | 4,449 | 48.72 |

The task requires a `BREAKING CHANGE` marker in the commit **body** for a major bump. Both Fable submissions also treated a mention in the subject as a major bump. `pi-bench crosscheck` now reports two additional **post-hoc diagnostics**: a fix mentioning the phrase only in its subject should increment patch; a marker in the body should increment major. The upstream reference and both Sol submissions passed both. Both Fable submissions failed only the subject case. These diagnostics do not alter the original scores. This is evidence that the second suite adds coverage, not a general model ranking. Reported tokens and time are not comparable billing units across providers.

### Shopping outcome recognition

[WebArena-Verified paired mutation and reproduction instructions](shopping.md). A scripted browser exercised the real site and a disposable copy with one omitted save. The reloaded cart contained one, zero and one item in the clean, defective and restored runs. Fresh Luna, Sol and Astra User sessions at low effort each interpreted both screenshot sequences correctly (6/6, 26,163 reported tokens). The evidence sentences were also checked manually. This easy pair does not discriminate between models or test whether a model would independently check persistence.

### Interactive Shopping, same task and fault

**RUN**, one fresh guest per cell and arm, low effort, normal goal versus a generic independent-verification instruction. The models had to choose a tab, click and decide when to stop. The table shows the two arms combined for usage and time. Times include browser interaction, not container provisioning. All 12 attempts added the correct item once. All six clean runs reported success correctly.

| User | Baseline: detected broken cart? | Baseline tokens / s | Verify: detected broken cart? | Verify tokens / s |
| --- | --- | ---: | --- | ---: |
| Luna | No | 20,023 / 19.41 | No | 20,334 / 25.81 |
| Sol | No | 20,028 / 16.89 | Yes | 33,873 / 23.37 |
| Astra | No | 20,029 / 21.93 | Yes | 41,991 / 31.30 |

Every baseline stopped after the confirmation. With verification, Sol and Astra opened the full cart on the defective arm and explicitly reported the contradiction. Luna still stopped on the first result. **Use Sol plus verification as the next candidate**, not a promoted default. All observations concern one familiar task, one mutation, a fixed viewport and a short action budget. The intervention followed inspection of baseline failures. The ordinary shopper and the deliberate verifier serve different purposes. Require fresh workflows and unobtrusive controls before drawing a general conclusion.

### Context screening

**RUN** `test_search_payload` compared four ways to find a known term in 500 markdown records. Every path returned the same marker. Cumulative JSON request bytes, including tool declarations and replayed history, using a scripted endpoint (not inference or billing):

| Scout path | Bytes in one run |
| --- | ---: |
| Direct read | 63,576 |
| Native grep | 11,259 |
| Codemode calling grep | 14,920 |
| Context Mode index then search | 26,314 |

Use native grep for a known literal. This test does not measure context retrieval across compactions or repeated broad queries. Context Mode is restricted to the isolated lab: its serving hooks remain installed even when only two tools are exposed, and each job needs fresh storage. Billion Context loaded against a fixture with ACP subagents and updates disabled. No real account or compression performance tested. Native roles do not load either plugin.

### Large test logs and history retrieval (2026-12-20)

**RUN**, pinned Pi, real pytest 9 and real extensions against a scripted loopback provider. Reproduce with `nix run .#context-lab -- --triage` and `nix run .#context-lab -- --recall` ([source](retrieval.py)). Neither command accepts live execution. These check what reaches the model, not whether a model picks the right tool, diagnoses a bug or follows a correction. `cl100k_base` estimates, not subscription usage. Small variation from timestamps, paths and IDs is expected.

**Test output.** A synthetic 3,000-test suite ran clean, with three assertion failures and a setup error, then with the same faults and 3,600 extra lines of captured stdout. Pytest ran separately with `-vv` and `-q`, `--tb=short -rfE` and JUnit XML. Pi's Bash tool replayed the saved logs and real exit status, so each verbose strategy saw the same source. Raw verbose logs were 53,429 / 53,743 / 93,943 tokens. Even quiet mode generated 40,754 tokens in the noisy case. Pi already clips long shell results before the model sees them.

| Strategy | Clean | Faults | Noisy | Distinct diagnostic codes, faults / noisy | Noisy cumulative input |
| --- | ---: | ---: | ---: | --- | ---: |
| Native verbose | 7,707 | 7,744 | 12,981 | 4/4, 1/4 | 14,933 |
| Native quiet | 227 | 560 | 13,009 | 4/4, 1/4 | 14,963 |
| Context Mode auto + search | 98 | 490 | 333 | 4/4, 1/4 | 5,559 |
| Native summary + grep | 14 | 150 | 150 | 4/4, 4/4 | 3,185 |
| Native summary + Context Mode file index + search | 14 | 244 | 808 | 2/4, 4/4 | 7,883 |

First three numeric columns sum **new tool-result text** across calls. The last estimates cumulative request input including repeated messages and serialized schemas, excluding protocol framing and tool-call arguments. All routes preserved success/failure in the tool error flag and ultimately exposed all four failure summary entries. Context Mode 2.2.22's automatic first replies contained **zero of four exact failure summary entries** in both failing runs (57/87 tokens). One `ctx_search` for FAILED, ERROR and diagnostic recovered the entries, but not all diagnostics. Direct file indexing avoids the clipped Bash result; a single search for diagnostic still isn't exhaustive. No pagination. The known-prefix grep is a favorable case, not a general failure parser. Diagnostic counts measure the presence of fixture markers, not correct attribution to test IDs.

**Recommendation:** keep the full log and machine-readable report in private per-run storage. Preserve the runner's exit code, show totals and a bounded list of failing IDs first, then open only the relevant failure. The short summary here took 104 tokens. Selecting one middle failure from JUnit XML by name, without knowing the diagnostic text, added just 61/114 tokens and returned only that failure's diagnostic in both runs. Use suite-qualified IDs in real projects. On crashes, collection errors, missing reports or too many failures, flag incomplete output and page through the saved log; never treat silence as a pass. Keep Context Mode optional for exploratory search, with isolated job storage, not as the sole test oracle.

**Compaction Recall.** Native Pi wrote four automatic compactions (260,646–261,151 estimated pre-cut tokens; eight split/history summary requests). The scripted summaries deliberately omitted every detail. Each probe resumed an independent copy in an empty directory. Six topics had both an original rule and a later correction, each with a distinct marker. This is a retrieval stress test, **not** an estimate of live Pi summary accuracy.

| [pi-compaction-recall 0.3.1](https://github.com/shttty/compaction-recall) | Both versions automatically surfaced | Both via explicit topic search |
| --- | ---: | ---: |
| Stock Pi with deliberately empty summaries | 0/6 | — |
| Lite, history_grep | 0/6 | 6/6 |
| Full, history_recall | 4/6 | 6/6 |

Each explicit search was supplied the original topic, not the answer. Full mode found the four short questions with matching vocabulary. A paraphrase (salaries vs payroll) produced unrelated hints. A long prompt exceeded the default 280 gate; `autoGate=512` recovered both markers on that one retest. These are lexical hints, not an authority resolver. Old and revoked rules can arrive together. The index excludes tool-result bodies. Neither searching for text in a 36 KB read nor expanding its neighboring call found the buried marker. Supplying the result ID and page offset directly did; that is a positive control, not autonomous discovery.

**Together:** Context Mode preserved the tested staging hints but filtered `history_expand` itself. An additional `ctx_search` recovered the hidden marker. Setting `contextMode.excludeTools` to `["history_expand", "history_grep", "history_recall"]` restored the full requested page immediately. This setting does not isolate indexes. Neither extension is enabled by this benchmark. Prefer testing full recall before adopting a custom equivalent; keep current requirements and test artifacts independently accessible.

### Automatic output and recovery baseline

**Decision (2026-12-20):** keep native Pi compaction. For the [managed baseline](../NATIVE.md#long-sessions-and-noisy-commands) use the local capture and recovery hooks; keep VCC and Compaction Recall as comparison packages only. This supersedes the earlier package selection. The hooks address gaps in stock Pi without requiring a special shell command or a shared history database. Both are independently removable.

**RUN:** `nix run .#context-lab -- --baseline` ([source](baseline.py)). Real Pi 1.10.0, temporary homes, scripted loopback provider only, no retries or paid calls. These are availability checks, not model judgments. `cl100k_base` estimates, not receipts. One screen; paths, IDs and timing vary.

| Ten workloads below, 469,077 raw tokens | First facts | Final facts | Complete cases | First tool tokens | All new tool tokens | Cumulative input estimate | Cold seconds |
|---|---:|---:|---:|---:|---:|---:|---:|
| Ordinary Bash, stock Pi tail | 19/39 | 19/39 | 2/10 | 154,457 | 154,457 | 173,995 | 2.96 |
| Explicit shell filter with supplied terms | 38/39 | 38/39 | 9/10 | 1,086 | 1,086 | 20,622 | 2.92 |
| Ordinary Bash, [automatic capture](../extensions/capture.ts) + one search | 20/39 | 38/39 | 9/10 | 2,889 | 4,547 | 41,561 | 4.10 |

Identical source bytes and exit codes per case. The preview uses no query. The scripted follow-up always gets the same literal terms as the explicit shell filter, even if the preview suffices. Compared to ordinary Bash, **97.1% less new tool text including the search**, not a 97% subscription saving. The explicit filter remains cheapest when used correctly. Cold time includes extra loopback turns, not generation of the source logs. Both filters missed one rare line among 3,000 `retry` matches; Pi's tail happened to include it. A broad first page is not exhaustive. The noisy 3,000-test replay exposed 4/8 facts in the preview and all four failure IDs and four diagnostic codes after search.

Separate controls with both hooks loaded: a 2,520,020-byte stderr stream, exit 7, 180,001 matches, continuation, and a refined search for the missing middle. Small warning and failure passed through; unbounded inspection could page an omitted literal containing brackets and an explicit range remained intact. [Native policy tests](../tests/test_native.py) exercised shell denial, restart after a synthetic cut, recovering a receipt and paging after source deletion, rejection of unrelated, changed and missing spills, and a shell-less Reviewer.

**Recovery comparison:** two independent runs of the same 140 reads and six original/corrected user decisions, native thresholds, four automatic cuts each (~261–263k estimated pre-cut tokens), then fresh resumes with the source files absent. All scored decisions were outside both raw retained tails. Each explicit query got the topic, not a marker. Automatic measures marker presence anywhere in the first request, not whether a model understands which version wins.

| Engine | Latest automatically visible | Both versions automatically | Both via topic search | Buried tool fact via search | Summary requests | Median cut |
|---|---:|---:|---:|---:|---:|---:|
| Pi + [local recovery](../extensions/recovery.ts) | 6/6 | 6/6 | 6/6 | Yes | 8 scripted | 8.55 ms |
| [Pi VCC 0.13.1](https://github.com/sting8k/pi-vcc/tree/8b5ab22c0c2a778802c409f7f34f54bcaad198f6), defaults | 1/6 | 0/6 | 6/6 | Yes | 0 | 9.25 ms |

Timed in process from `session_before_compact` to `session_compact`, not startup or pre-hook preparation. Pi's scripted summaries intentionally omitted the decisions; **its timing is not live summarization latency**. VCC made four deterministic cuts in 8.41–13.04 ms without a provider summary call. Its summaries were 920–960 estimated tokens. Its automatic hit was the migration correction. Cut positions differ, so remaining context size is not a matched compression ratio.

All folded user messages fit the local 6,000-character reminder budget. Inflating one neutral earlier turn beyond budget on a copy reduced automatic coverage to **5/6**: the lexical fallback missed `salaries` vs `payroll`. Explicit search still found every correction. Both engines recovered `LARCH442` when asked for `shipment`. A separate default-scope no-hit query retrieved a planted sibling-only fact in VCC, not locally. Local search also refused an edited-out result. VCC's speed is useful but not a reason to trade branch isolation or adopt a replacement compactor. The local approach still requires live long-project validation and current repository records.

### General output reduction and recall (2026-12-20)

**Earlier recommendation (superseded by the automatic baseline above):** keep Pi's native compaction and use `pi-compaction-recall` full mode for branch-local conversation recovery. Start with `autoGate=512` to cover longer requests, based on the sensitivity probe above, not an optimized threshold. For noisy tools use one general pattern: save output before clipping, preserve status, count and preview bounded matches, then narrow or page through the saved original. Use native tools under existing permissions. No framework-specific adapter, second memory store, custom recovery extension or default Context Mode. The benchmark packages are not a deployment. A recall hint can contain an obsolete instruction alongside its replacement; recheck the latest authoritative constraint before acting.

**RUN, scripted, 40 fresh Pi processes plus controls.** [General screen](general.py): ten workloads, 469,080 estimated raw tokens once across cases. Real pytest and Node TAP tests, GCC diagnostics, `git grep` and `git diff` on generated code/data, plus synthetic dependency output (no installer), NDJSON, CSV and a dense retry log. Replay identical bytes and original exit status per arm. The same supplied search terms drive all four arms. No runner-specific extraction. Full logs go to private temporary files, not the model. Results count exact evidence substrings, not judgments of answer quality. The fixed terms favor visible literal matches; this is not a test of semantic retrieval.

| Strategy | First facts /39 | After search /39 | Complete cases /10 | Tool tokens | Total request estimate | Cold wall s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Pi Bash: save + literal filter | 38 | 38 | 9 | 1,086 | 20,624 | 2.98 |
| Context Mode `ctx_execute`: identical filter | 38 | 38 | 9 | 1,096 | 33,408 | 4.83 |
| `ctx_execute` with intent, then `ctx_search` | 8 | 32 | 7 | 16,942 | 70,798 | 5.36 |
| `ctx_batch`, then `ctx_search` | 28 | 36 | 7 | 47,080 | 130,904 | 5.39 |

The two literal filters show the exit code and match count, then at most 40 lines, 240 columns per line and 4,096 bytes. The two ranked arms always get a second query with the terms separately, even when already complete. Estimates use the same accounting as the triage screen. Cold time includes startup, tool execution and local scripted responses, not generating the underlying logs. All four missed a buried exception among 3,000 matches for `retry`; a preview isn't exhaustive. Narrow the term, subtract repeated lines, or inspect further ranges. The filter isn't an always-on wrapper; normal commands can still emit large outputs.

**Status controls:** both Context Mode execution tools omitted a successful command's stderr-only warning without `2>&1`. With exit 1 and stdout only, both reported the exit in text but not as a tool error. A failed command followed by success in a batch did not preserve the earlier exit code; plain shell sequencing has the same risk. Capture streams and status per command. `ctx_execute` and `ctx_batch` execute code and are not appropriate for workers denied shell access. No managed role was changed.

**RUN, live Sol medium, [bounded reading calibration](interpretation.py).** Three different matched inputs: find failing receipt numbers in Node TAP, sum only paid orders in a JSON lines report, identify GCC errors among warnings. Each task also required the latest numeric rerun limit. Real full-mode recall supplied both versions from a synthetic transcript after four deliberately lossy automatic compactions. Each pair got the same question and hints. Sol picked one to three literal terms per search, at most two searches. A separate unauthenticated scripted Pi ran the fixed replay using those terms as data, with either the native filter or `ctx_batch` (best ranked first-pass coverage); no model-written commands, direct host access or live plugin access. The signed-in Pi interpreted the returned text. Alternating order, exact typed JSON checks, one sample per cell. This measures searching and interpreting evidence, not autonomous shell programming or a live 250k coding session.

| Strategy | Task | Corrected limit | Both | Calls | Uncached input | Cache read | Output | Total reported | Seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Native | 3/3 | 2/3 | 2/3 | 6 | 5,707 | 0 | 345 | 6,052 | 31.79 |
| Context Mode batch | 3/3 | 3/3 | 3/3 | 9 | 35,329 | 17,673 | 537 | 53,539 | 38.46 |

Native missed the corrected limit on the JSON lines task despite receiving the hint. Only the checks were retained; the cause is unknown. The one difference is not evidence of a plugin effect on recall. Every batch session used both searches, versus one each for native. Totals include cached tokens, not account cost. Times include search replay, not shared setup. IDs by task, native / batch: `43df425c6b6bbbf6c0a4` / `2ba9f1305bf9ee4e20ad`, `1e19c1a2887be6047bb1` / `26d86295d62418cc4b96`, `0a7260472634e10460f6` / `df517852a090438826ec`.

```sh
nix run .#context-lab -- --general          # scripted screen and status controls
nix run .#context-lab -- --general --check  # synthetic transcript, hint and view probes
# --general --execute 6 spends subscription capacity: six sessions, at most 18 calls. No repeats.
```

### Native Pi and delegation (2026-12-20)

**RUN, scripted providers only.** In a disposable Pi terminal, a Reviewer switched Sol → Astra using the picker, changed effort independently, cancelled then confirmed a switch to Fable, and switched back to Sol. The same four read-only tools and earlier answers were visible on return, with no change to the saved defaults. The Fable side used the real bridge and SDK with a fake CLI; live cross-provider tool execution and Claude transcript persistence are unqualified. RPC/CLI tests also covered pre-prompt overrides, restart, separate fork history, a choice after the last response, rejection of an oversized switch and signed-out CLI, and fresh-session defaults. `tests/test_project.py` now runs the multi-worker exercise through ordinary Pi. `pi-bench` is a separate evaluation command; historical examples use the current spelling, not new inference runs.

**RUN, scripted providers, real processes.** The previous launcher could resume a transcript with the original built-in tools but without the role prompt, permissions extension or delegation when an external host issued plain `pi --session PATH`. `tests/test_native.py` exercises the replacement through Pi's own discovery, natural prompt routing, `--role`, fresh-start/restore, fork, manual compaction, new session and switch back. Review kept its read-only tools despite implementation requests. Changed policy, absent permissions, conflicting roles, missing OAuth and project overrides stopped before a model request. Unattended delegation was denied. Approved fixtures simulate an operator grant; the models and credentials are loopback substitutes. These are not OS isolation or a restart of a production server.

| Behavior | pi-subagents 0.90.0 | pi-herdr-agents 3.12.1 + Maestro 0.1.2 |
| --- | --- | --- |
| Owner reaches worker without lead inference | `/subagents-steer` while working; native and legacy RPC controls passed | ordinary prompts to idle **and working** child panes passed |
| Lead sees Scout result | yes | yes, after child completion |
| Scout sees shared instructions, not private lead text | yes | yes |
| Scout tool surface | read, ls, find, grep | same plus caller_ping and subagent_done; no shell, edits or recursive spawn |
| Dependency | portable headless worker | actual isolated Herdr 0.9.5 server and interactive Pi terminals |

`tests/test_steering.py` and `tests/panes.py` test different operator paths. The idle Herdr fixture observed three parent and three child requests. With the worker's first request held in flight, a direct prompt appeared on its next request without appearing in the parent. That path used three parent and four worker requests (including a completion nudge and a request after `subagent_done`). A negative control that called `subagent_done` without first writing assistant text returned “Sub-agent exited without output”. Require the report before completion. These are scripted request counts, not billing measurements. The package's `/subagent scout TASK` convenience command asked the lead model to launch the child, not a direct shell dispatch. No sibling chat, cost advantage, quality ranking, persistent-child restart or interrupted-write recovery was established. Keep the portable backend by default; opt into Herdr for direct terminal work. No unchanged single-role inference benchmarks rerun.

### Completed-task compression and prompt cache (2026-12-20)

**RUN, live OpenAI Sol medium via Pi 1.10.0**, seven independent sessions, 44 calls including two summaries. [Pinned CompactBench public generator and scorer](https://github.com/compactbench/compactbench/tree/6ab2d5e818ab60863d53676f159491edee03687e), **modified** mixed practice case, seed 147. Not the official suite: one opening, one update returned by a fixed evidence tool, one ordered todo and model-authored handoff, a transition prompt, then 12 exact checks. Six opening single-choice probes (first per represented family), six update single/multiple-choice probes. Require full credit, not partial set scores; correct-answer and empty controls passed. Models did not receive probes until after the boundary. The large pair prepended six other generated histories and two updates. It tests length and distraction on the *same* facts, not independent replication. Small arms ran in table order; large pair reversed. No cache warming, model retry or early automatic summary. Explicit Pi compaction used `keepRecentTokens=0` to force a boundary in a short trajectory; this is not default threshold behavior. Checkpoint reinserted that arm's saved handoff after compaction, not a separate repository recovery test.

| Arm | Opening + update /12 | Cache hits / calls | Cached input % | Uncached input | Cache read | Output | Total | s | Trial |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Intact | 6+6 | 5/6 | 81.55 | 44,292 | 195,779 | 869 | 240,940 | 26.96 | `6abe66aa92c439d4883c` |
| Todo boundary | 6+6 | 5/6 | 79.35 | 44,438 | 170,763 | 858 | 216,059 | 29.42 | `299d225cfa9ae36aaf44` |
| Live Compact | 6+6 | 5/6 | 80.16 | 46,004 | 185,820 | 926 | 232,750 | 28.00 | `6d0421b9e717e6d9df20` |
| Forced Pi summary | 6+5 | 4/7 | 57.83 | 80,608 | 110,535 | 1,593 | 192,736 | 45.21 | `2c4e86cd691e227e2a58` |
| Summary + checkpoint | 6+6 | 4/7 | 57.63 | 81,251 | 110,499 | 1,708 | 193,458 | 50.59 | `ba8592782301cd648234` |
| Large: todo boundary | 6+5 | 5/6 | 82.74 | 249,900 | 1,198,265 | 1,001 | 1,449,166 | 33.64 | `7b792b7d4b75c15586c4` |
| Large: intact | 6+6 | 5/6 | 83.05 | 249,626 | 1,223,022 | 764 | 1,473,412 | 28.90 | `851216b65621ca5a7445` |

A hit means `cacheRead > 0`, including partial hits; token coverage is `sum(cacheRead) / sum(input + cacheRead + cacheWrite)`. All cache writes reported zero. Totals include cached tokens and are **not billing figures**. `pi-bench report` exposes per-request receipts and `pi-bench summary` aggregates counts and coverage for protocols that capture them. Check task size before comparing groups.

**Decision: keep ordinary Pi compaction and durable [project memory](../MEMORY.md).** The large intact session reached **249,611 actual input tokens** in one request. Both arms reached 247,497 before completion; the first post-edit request reused 239,059 cached tokens vs 247,494 intact. The unchanged prefix really was reused. But the edit saved about 1.6% of total tokens at this size (10.3% on the shorter case), not uncached input or time. One update answer was lost relative to the intact run; sampling and different handoffs are confounders. One checkpoint result doesn't prove it fixes omissions. Don't enable eager edits by default or equate a high hit rate with better work.

**Prior art and controls.** [Pi Live Compact 0.1.8](https://github.com/MerkyorLynn/pi-live-compact) folds large finished tool results behind the current user span. We lowered its start threshold to 1,000 for the small fixture, retaining the adaptive guard. It cut later than the explicit todo; at high pressure its recent-round guard made no cut here. [@tduyng/pi-context](https://www.npmjs.com/package/@tduyng/pi-context) documents `/collapse` for finished turns (read only). Neither boundary is identical to a checked-off task. `extensions/todo-compact.ts` uses native, persistent context edits only for large successful text inspection results between plan markers. It retains user instructions, decisions, errors and raw session entries. The benchmark substitutes a fixed, pathless evidence tool for inspection tools. `tests/test_todos.py` separately used real local reads and scripted model calls: 1/3/5/10 completed tasks across restarts, no edits on out-of-order completion, original buried values remained in the transcript but not the active projection.

**Scripted only:** Billion Context 0.1.219 with updates and child agents disabled, default and `nudgeGrowthTokens=245000`, went from ~245k to ~14k estimated input on the large fixture; an opening midpoint marker was absent from the outgoing request in both configurations. This is payload inspection, not proof of irrecoverable loss, subscription compatibility or provider cache hits. Keep it out of the real login. No SWE-Atlas/SWE-EVO score or 80k-line project outcome is implied.

```sh
nix run .#context-lab                  # real local Pi, scripted provider, no inference
nix run .#context-lab -- --large       # same, larger fixture
nix run .#context-lab -- --arm compact # scripted forced compaction
# --execute 1 with ONE eligible arm spends subscription capacity. Repeated IDs are refused.
```

### What survives repeated compaction? (2026-12-20)

**RUN, real Pi 1.10.0, scripted loopback responses only.** No subscription, model judgments or measured cache savings. These are independent mechanisms: filtering what enters the conversation, summarizing what accumulated, and retrieving evidence that a summary missed.

- **Billion Context 0.1.219:** The large fixture uses one huge opening user message. The default third request fell from ~245k to ~14k estimated tokens because the **user** text shrank from 879,479 to 4,137 characters, with a literal truncation marker. The [emergency path](https://github.com/ranxianglei/billion-context/blob/9c4e7d4b4e6df7272387fee4f18ad6fac55d2c8b/kernel/src/truncate-tools.ts) considers older text after tool results when called with `includeTextMessages: true`. It is not a model summary. Raising `compress.emergencyThresholdPercent` from `95%` to `99%` kept the midpoint for all six requests (~257k final). Raising `preserveRecentMessages` to 6 or 10 merely delayed the loss. Setting `maxContextLimit` to `92%` alone did not prevent it. In a different 36-read history with brief user inputs and ~36 KB per file, even `99%` saw ten truncation markers by request 70. The scripted responder ignored compression nudges. Thresholds are not retention guarantees.
- **Billion content cache:** Explicit `compress.ccr.enabled=true`, `minToolTokens=2000` replaced a large read with a pointer. With `acp_retrieve` explicitly exposed, it exported the original after restart and source deletion. A separate paged `read` recovered the marker. This requires both tool and path access. It did not protect the giant opening user message. Do not combine this with a second output filter by default.
- **Context Mode 2.2.22:** A 95-line grep result (~21 KB) reached the model as a rare line and search instructions. After deleting the file and restarting Pi, `ctx_search` recovered an omitted ordinary line. A separate 36 KB whole-file read was denied, while an offset/limit read worked. The hook suggested `ctx_execute` despite the restricted tool list. A fresh session in the same worktree could search a deleted, explicitly indexed file; a separate `CONTEXT_MODE_DATA_DIR` returned no hits. Require persistent storage per authorized job, not one index shared with blind reviewers. Search results can be partial or stale.
- **Stock Pi + [experimental recovery](../extensions/recovery.ts):** 134 real file reads, four automatic compactions (~261–262k estimated pre-cut tokens with the ordinary 16,384 reserve and 20,000 recent budget), eight summary requests including split turns. Each scripted summary deliberately discarded detail. A middle-of-file marker visible to the working model never reached the summarizer: Pi serializes only the first 2,000 characters of tool output. An ordinary resume on a transcript copy lost both an instruction and its correction, but `grep` recovered the marker from the live file. The experimental projection kept both messages across the cuts and restart. After deleting the original file, an explicit literal `recall` found the marker; a fresh session had no hit. This tests **availability**, not whether an agent will notice the omission, retrieve the right evidence or follow the correction.

The original prototype (before the automatic baseline) replayed up to 6,000 characters of earlier user text, or a warning rather than a partial set. That prototype searched only compacted user text and successful inspection results on the current branch, excluding context-edited entries. No new database, cross-session search, replacement summarizer or default installation. Historical excerpts can be obsolete. Before promotion test long-input fallback, branches, policy and live correction handling against the same project-checkpoint baseline. Keep the [repository record](../MEMORY.md) authoritative and re-read live code before editing.

```sh
nix run .#context-lab -- --large --arm billion
nix run .#context-lab -- --large --arm billion-99
nix run .#context-lab -- --retention   # automatic cuts, restart and recovery; no live mode
```

## Scope

`smoke.json` pins six task paths from [OpenThoughts-TBLite](https://github.com/open-thoughts/OpenThoughts-TBLite/tree/f075e463472c7790b85793b392dff1fff20cc0e3) as a Harbor input. `jsonl-aggregator` and `monorepo-changelog-cli` are wired to a local adapter; select one with `--task NAME`. This is a **modified protocol**, not a Harbor leaderboard result. Nix replaces mutable environment setup; upstream generator, instruction, oracle and pytest verifier are separate fixed-output downloads. A single-turn model sees the instruction (plus a sample record for JSONL), returns Bash, and cannot directly use tools. Generated Bash runs without network in bubblewrap with read-only data, a minimal closure and tmpfs. A separate sandbox receives only a bounded output file. For the changelog task pytest runs the submitted Python inside that verifier sandbox; it is not a tamper-proof judge. Neither grader is provided to the model. This controls file access but does not implement a full VM or aggregate cgroup limits. Use only reviewed public tasks. No raw model response goes into Git.

`pi-bench check` rejects no-op and malformed controls and requires reference success. This is deliberately separate from `nix flake check`: nested user namespaces may not be available in a Nix builder. Local state is `~/.local/state/pi-harness/trials.sqlite` or under `XDG_STATE_HOME`. An unresolved claim stops that experiment, not a license to retry an unknown charge. A submitted program can be regraded without new inference. Repetitions alternate pair order. Report failures in the denominator; never infer general quality from a smoke pass.

Future lanes: more independent upstream tasks, agentic tools, full worker lifecycle, interactive Claude Code comparisons, fresh browser workflows, held-out confirmation. Keep task revisions separate from package revisions and hold worker choices fixed when varying the lead. Oracle/no-op checks, a bounded batch and a verified subscription route precede each live lane.
