# Evaluation log and protocol

## 2026-12-20: calibration, not a ranking

**RUN** Two actual `openai/gpt-6.2-sol` medium one-shot trials via Pi OAuth, JSONL aggregation, same input and verifier. No other inferencing agent was involved in grading. The intervention is the 5.4.0 Ponytail **skill text**, not its extension hooks.

| Trial | Variant | Result | Uncached input | Cache read/write | Output | Pi seconds | Script bytes |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| aaecbe309055ee0b8d17 | stock role prompt | pass | 801 | 0/0 | 406 | 9.57 | 1169 |
| efda6cc7d8a3e5f351dc | + Ponytail | pass | 1601 | 0/0 | 430 | 10.03 | 1109 |

The second batch skipped the completed first claim. No Claude trial. This single fixed-order pair measures plumbing and prompt overhead; it does **not** show a quality difference or predict engineering performance. Total reported tokens 3,238, not an invoice or subscription percentage.

**RUN** Nix tests with the real Pi process and scripted local responses, without model calls:

- Nicobailon 0.90.0 and Tintin 0.27.0 both ran a distinct read-only child, read the fixture, and returned the marker to the parent. Nicobailon added `contact_supervisor` by default; its `intercomBridge.mode = off` was necessary for the exact tool set.
- Both ran a nested frontend → User simulation, denied the unrelated worker, and returned the observer marker. The endpoint checked the observer's tools and absence of parent, project and implementation canaries. No browser or usability inference involved. For no tools, use empty `tools:` in Nicobailon, `tools: none` in Tintin.
- Intercom 0.19.0's broker/client delivered messages both ways, excluded another job from the roster and delivery by ID, rejected an ambiguous name, and queued a message for a disconnected target. Require live receipts; `delivered` alone includes queued mail. Scope is routing, not OS security. No live Herdr or owner session involved.

## Scope

`smoke.json` pins six task paths from [OpenThoughts-TBLite](https://github.com/open-thoughts/OpenThoughts-TBLite/tree/f075e463472c7790b85793b392dff1fff20cc0e3) as a Harbor input. Only `jsonl-aggregator` is wired to a local adapter. This is a **modified protocol**, not a Harbor leaderboard result. Nix replaces mutable environment setup; upstream generator, instruction, oracle and pytest verifier are separate fixed-output downloads. A single-turn model sees the instruction plus a sample record, returns Bash, and cannot directly use tools. Generated Bash runs without network in bubblewrap with read-only data, a minimal closure and tmpfs. A separate verifier receives only a bounded output file. This controls file access but does not implement a full VM or aggregate cgroup limits. Use only reviewed public tasks. No raw model response goes into Git.

`pih check` rejects no-op and malformed controls and requires reference success. This is deliberately separate from `nix flake check`: nested user namespaces may not be available in a Nix builder. Local state is `~/.local/state/pi-harness/trials.sqlite` or under `XDG_STATE_HOME`. An unresolved claim stops that experiment, not a license to retry an unknown charge. A submitted program can be regraded without new inference. Repetitions alternate pair order. Report failures in the denominator; never infer general quality from a smoke pass.

Future lanes: more independent upstream tasks, agentic tools, full worker lifecycle, standalone Claude Code calibration, browser controls, held-out confirmation. Keep task revisions separate from package revisions and hold worker choices fixed when varying the lead. Oracle/no-op checks, a bounded batch and a verified subscription route precede each live lane.
