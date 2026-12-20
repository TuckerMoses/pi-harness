# Resuming a large refactor without the chat

The repository, not a particular model's transcript, is the durable record. Adapt to the project's existing docs and decision records. For an unfamiliar repository, first identify the owner, scope and no-touch areas; do not initialize these files or run project code without authorization.

## Smallest useful set

- `AGENTS.md`: link to the current plan, commands and non-negotiable constraints. Do not replace the project's instructions. Keep the entry point short enough for every fresh worker.
- `docs/refactor/map.md`: component boundaries, callers, dependencies, ownership, public interfaces, data migrations and compatibility invariants. Link each important claim to a symbol, test, or explicitly dated decision. Prefer generated dependency lists to stale transcriptions.
- Existing ADRs, or `docs/refactor/decisions.md`: stable ID, date, status, authority, choice, rejected alternative, rationale, implications, **supersedes** link. Mark the old entry superseded in the same change. Conflicting sources require a decision, not a majority vote.
- `docs/refactor/plan.md`: ordered, reversible slices with prerequisites, allowed files, acceptance/rollback conditions and owner. Record only one active writer per overlapping scope. Keep current status here, not in three competing lists.
- `docs/refactor/checks.md`: baseline and verification receipts. Name exact revision or working-tree diff, command, environment, date, outcome, known failures, regressions tested, and checks *not* run. Link to reproducible fixtures instead of copying logs or credentials.

Update a slice alongside its code and tests, not at the end of a long conversation. Do not commit without authorization. Keep private evidence out of public history.

## Completion record (copy into the plan)

```md
### R-___ — <behavior-preserving change> [planned | active | blocked | verified | reverted]
Depends on: …  Owner: …  Scope / exclusions: …
Contract: …  Applicable decisions: …  Superseded instructions: …
Changed: <paths/symbols and why>  Baseline / diff: …
Evidence: <checks.md links, including a negative control>  Unverified: …
Rollback: …  Remaining risk / open decision: …
Next: <first concrete action, required inputs, stop condition>
```

A model finishing a todo is not proof that a slice is verified. Require actual verification before advancing status. Preserve failed checks. Give a fresh Tester the contract without the implementation rationale and a fresh Reviewer the contract and changed paths; inspect each result before accepting it.

## Cold-start drill

Start a new session with no prior messages. Read the entry point and current plan, inspect branch, revision and working-tree status, then follow links for the active slice. Reconstruct its contract, live and revoked decisions, blockers, last verification, rollback and next action **before writing**. Check these against current code and tests. On disagreement, stop and surface the mismatch; do not silently restore the old plan. Rerun the cheapest discriminating check if authorized. A second operator should be able to score those fields against the repository without consulting chat.

Keep the active dependency neighborhood in context; use fresh workers for bounded investigations. Treat tool excerpts, semantic indexes and summaries as disposable hints. Re-read primary sources for exact values, stale references, authorization, and anything a later change may have invalidated.
