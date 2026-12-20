# Ordinary Pi, managed roles

Experimental, for trusted projects on Pi 1.10.0. Use the regular `pi` binary and the regular Pi home. No new launcher, routing model, login copy or second session index. The model reads project instructions and can edit real files. **Do not enable on an unreviewed Pi installation or an untrusted checkout.**

## Home Manager

Pin this flake, import `inputs.pi-harness.homeManagerModules.default` and provide the matching Pi package once (the module does not replace an existing `pi`). Example:

```nix
programs.pi-harness = {
  enable = true;                    # also provides pih for trials and admin
  native.enable = true;
  native.backend = "portable";      # or "herdr" on a compatible machine
  lowVerbosity = true;              # optional; reasoning effort is independent
  btw.enable = true;                # optional; auto-load /btw in ordinary Pi
};
```

Review collisions before activating: `.pi/agent/agents`, `.pi/agent/extensions/{pi-harness,subagent/config.json,pi-permission-system/config.json}`, optional `extensions/low-verbosity.ts` and `herdr-agents/config.json`. Do not load a second delegation plugin. With optional `team.references`, Home Manager appends exact document links to a Home Manager **text** `AGENTS.md`; supply only non-secret documents. An optional `project.frontendDesign` is disclosed in Frontend instructions. Store paths are world-readable. Do not put account state in Nix.

Pi owns `settings.json` and `auth.json`. Merge these fields into settings yourself, retaining the rest; do not replace the file with this fragment. Review existing trusted project grants, packages, startup extensions, agents, MCP and provider configuration separately. Previously granted trust can override the fallback. The role check rejects model and MCP override files, certain project configs and incompatible settings; it cannot suppress code Pi already loaded.

```json
{
  "defaultProjectTrust": "never",
  "retry": { "enabled": false, "provider": { "maxRetries": 0 } },
  "cacheWarming": "off",
  "subagents": { "disableBuiltins": true },
  "compaction": { "enabled": true, "reserveTokens": 16384, "keepRecentTokens": 20000 }
}
```

The compaction values are Pi defaults. They leave a nominal 255,616-token threshold on the 272,000-token models, not a hard guarantee. No experimental compressor is auto-loaded. Check the [measurements](benchmarks/README.md) before changing them.

## Usage

```sh
pi                              # wait for the first request
pi 'Review the parser change'    # local heuristic → Reviewer (read-only)
pi --role engineer              # deterministic; use when scope matters
pi --role lead                  # coordinator with supervised delegation
pi --session /path/to/file.jsonl
```

`/role` displays the role. `/role scout` selects before the first prompt. For different work, start a **new session**. Roles are sticky by design: a follow-up cannot silently escalate a Reviewer to a writer. This also means a bad first classification requires a new session. The local lookup uses the existing registry, routing function and circuit breaker; it passes the first prompt to a short-lived local Python process over stdin, not to a separate model. A coordinator alone lazily loads the selected delegation backend. The role entry in the active branch binds workspace and generated policy revision. The main role checks Pi's provider type and catalog before selection; no model fallback, new API key or Claude route is requested. This is not a spending guarantee. Do not use model or effort overrides in managed sessions.

Native `pi --session` restores the policy from the installed extension, not from launch arguments. Incompatible or unmarked histories are refused **while the extension is present**. Use a fresh session for a policy upgrade. A transcript is not an executable policy: an unmanaged binary, `--no-extensions`, a removed/broken extension or another agent directory can still replay a transcript without these protections. Do not open managed sessions that way or assume that removing the extension makes old sessions safe. Pi can restore built-in tools from history. No extension can enforce its own presence before Pi starts. This is workflow policy, not a sandbox.

Writer roles can edit without confirmation per file. Shell and model-requested delegation require approval. Workers receive a fresh contract and named scope; Engineer, Frontend and Tester can write, but no worker receives a shell. Read-only workers inspect. Review the actual diff and evidence. The explicit host command interface, other extensions and humans are outside the model tool gate. Start with a reversible slice in a disposable working tree. Keep a [repository checkpoint](MEMORY.md).

## Long sessions and noisy commands

The [benchmark decision](benchmarks/README.md#general-output-reduction-and-recall-2026-12-20) is native Pi compaction plus branch-local Compaction Recall, with native capture and search for tool output. Recall is selected for integration, **not loaded by this module yet**. Don't rely on being able to search old tool-result bodies via conversation recall. Keep authoritative decisions in the repository and check for later corrections.

For any high-volume command, use the normal approval path. Save both streams privately **before** Pi can clip output, preserve each command's exit status, then return a short preview, match count and a handle to the original. Refine by literal, path, range or surrounding lines. A preview is not a complete result: if matches overflow the budget, narrow the query or page through them. If no matches explain a failure, inspect the tail and stderr. Use a runner's structured output when convenient, not as a requirement. Keep logs outside Git, restrict them to the authorized job, and remove them when done. Do not give shell-equivalent tools to read-only or shell-less workers.

## Side questions

With `programs.pi-harness.btw.enable`, Home Manager links the pinned [btw-pi 0.4.0](https://github.com/EgorYolkin/btw-pi) at `.pi/agent/extensions/btw.ts`. Pi discovers it at startup, including ordinary `pi --session` restores. After activation, use `/reload` in an idle existing session or restart. It does not load with `--no-extensions`.

`/btw What is SIGPIPE?` runs while the main task continues. `/btw cancel` cancels just that question. One at a time. Include your own context: the separate request receives neither the main conversation nor its tools. The card is saved in the session, not added to the main model's context. Each question uses subscription capacity. The Nix patch uses Pi's authenticated registry with minimal reasoning, no provider retries, a 1,200-token output limit, and separate session usage reporting. Only the registered OpenAI subscription models are enabled. Auto-loading alone makes no request.

## Choosing the delegation backend

- **Portable**: `pi-subagents` 0.90.0. Use a scoped `/subagents-steer <run-id> ...` to update a running worker. The approved tool input is `agent`, `task`, optional `async`. No arbitrary launch options. This remains the default.
- **Herdr**: `pi-herdr-agents` 3.12.1 plus Maestro 0.1.2. Requires an actual Herdr environment for Lead, configured for the legacy CLI backend, tested in Herdr 0.9.5. The approved input is `agent`, `name`, `task`. Switch to the worker's real Pi pane and talk directly. The worker must write the report as **assistant text first**, then call `subagent_done`. A bare completion can close the pane and leave the lead with no output. The host may nudge the worker to finish, creating another model request. The parent command `/subagent` can itself cause lead inference. Use the ordinary Herdr Pi state integration; the module does not install a second copy. No silent fallback outside Herdr. This is a personal option, not the portable default. Don't rely on restoring an interrupted worker via bare `pi --session`: a pane worker also needs the child runtime and launch identity. Ordinary restored workers without that identity are refused. No peer-to-peer messaging or automatic recovery guarantee. Do not assume portable concurrency or spawn limits apply to this backend.

Both backends are pinned, not mutable npm installs. See `tests/test_native.py`, `tests/test_steering.py`, `tests/test_todos.py`. The optional `tests/panes.py` must run only inside a **disposable** Highwind `--sandbox --herdr --no-attach` home with no login, never against an existing server. Pass the absolute `.#native-herdr` output, `extensions/low-verbosity.ts`, and `pih/` as its three arguments. It installs fixture files in the throwaway home, substitutes loopback providers and simulates an approval. The check is not part of a normal build.
