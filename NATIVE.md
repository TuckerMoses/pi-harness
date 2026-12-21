# Ordinary Pi, managed roles

Experimental, for trusted projects on Pi 1.10.0. Use the regular `pi` binary and the regular Pi home. No new launcher, login copy or second session index. External first-prompt classification is opt-in. The model reads project instructions and can edit real files. **Do not enable on an unreviewed Pi installation or an untrusted checkout.**

## Home Manager

Pin this flake, import `inputs.pi-harness.homeManagerModules.default` and provide the matching Pi package once (the module does not replace an existing `pi`). Example:

```nix
programs.pi-harness = {
  enable = true;                    # no CLI or second agent directory
  # bench.enable = true;            # optional standalone pi-bench
  native.enable = true;
  native.backend = "portable";      # or "herdr" on a compatible machine
  native.router = "local";          # or "gemini" / "openai"; see disclosure below
  # native.fable = true;          # optional, see subscription requirements below
  native.capture = true;            # optional; preview noisy native results
  native.recovery = true;           # optional; current-branch history after compaction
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

`/role` displays the role. `/role scout` selects before the first prompt. For different work, start a **new session**. Roles are sticky by design: a follow-up cannot silently escalate a Reviewer to a writer. This also means a bad first classification requires a new session. The default local route sends the prompt to the heuristic in a short-lived Python process over stdin, not to a separate model. All routes use the same local role registry, permissions and circuit breaker. A coordinator alone lazily loads the selected delegation backend. The role entry in the active branch binds workspace and generated policy revision. The main role checks Pi's provider type and catalog before selection. This is not a spending guarantee.

### Optional Decisions routing

Set `programs.pi-harness.native.router` to `"gemini"` ([Gemini Decision 2](https://ai.google.dev/gemini-api/docs/decisions)) or `"openai"` ([GPT-6 Luna Decisions](https://developers.openai.com/api/docs/guides/decisions)). Use the corresponding **one-line** `~/.config/pi-harness/gemini.key` or `~/.config/pi-harness/openai.key`, owned by you, mode `0600`, in a private directory. No symlinks or hard links. Never put a key in Nix, a prompt, CLI arguments, or a repository. Don't export a general provider key. Both use Pi's native classifier registry, not `/model`; Pi 1.10.0 has an OpenAI transport but needs a small direct Google adapter. This does not configure Gemini chat, replace ChatGPT OAuth or use subscription login for Decisions. The key is read at request time and not exported to child processes. Same-user code can still access the file.

**Enabling this sends your entire first text prompt to the selected API for each new automatic session.** The API account may be billed. Check usage limits and data terms first; Google lists free-tier input as used for product improvement and paid-tier input as excluded. Use `--role` or `/role ROLE` before sensitive prompts. These, selected sessions, resumed roles and delegated workers bypass classification. No workspace instructions, history or tools go to the classifier. Text pasted or piped into a prompt is part of it. Images, Pi CLI `<file>` attachments, injected extension input and prompts over 8 KiB require manual selection instead.

One request, five-second timeout, no retries, alternate providers or keyword fallback. The working model receives the original prompt. Reported classifier usage is recorded separately (`kind: role`); missing receipts do not imply zero cost. Only a known role with a valid distribution, confidence ≥0.8 and winning probability ≥0.6 can be selected automatically. The small [Gemini calibration](benchmarks/README.md#2026-12-21-first-prompt-routing) supported keeping this cutoff, not a guarantee of accuracy. The question routes by specialty, not whether every detail needed to begin implementation is available. On ambiguity or API failure the TUI offers a role picker; if cancelled, select `/role ROLE` and resend. In headless use, restart with `--role` if blocked. The classifier selects work, not approval; some roles can write files without a prompt. Specify a read-only role when that matters.

`/role` shows the active role and, when available, the original classifier’s top choice, confidence, runner-up probability and latency. The picker also shows scores on ambiguity. These diagnostics use the branch’s usage note, not a copy of the prompt. A manual choice can differ from the classifier’s recommendation. For Gemini choice questions, confidence equals the top probability. Upgrading the router code changes the policy fingerprint; start new sessions. Switching **only** between Gemini and OpenAI leaves established roles valid. `tests/test_native.py` uses loopback responses to verify both wire formats.

### Session-only models and effort

`pi --role tester --model astra --thinking high` overrides Sol medium for this session. `--model` takes a registry alias (`astra`, `sol`, `luna`, optionally `fable`), model ID or `provider/id`. Omit `--role` for first-request routing. Overrides apply to the direct session only. Workers still have their own fixed defaults.

Between turns, open `/model` and press **Enter** on the exact model (`gpt-6.3-astra`, `gpt-6.2-sol`, `gpt-6-luna` or optional `claude-fable-5-2`). Pi's full picker can include other matches; unsupported changes are rejected. Check the managed role status, not just Pi's selection toast. Effort stays independent: `/thinking` or Shift+Tab adjusts it. A switch that cannot preserve effort is rejected. **Ctrl+S is Pi's separate explicit save-default action**, not necessary for selection. Normal selections never write defaults. The active branch remembers both choices, including changes after the last answer. `pi --session PATH` restores them; an explicit CLI override replaces just that field. A fresh session starts from the role defaults.

**Optional Fable.** Only enable `native.fable` after verifying included usage, capacity and disabled paid credits/overage. The opt-in registers only Fable 5.2 through the pinned bridge. It checks `~/.local/bin/claude` (≥2.1.321), first-party Max/Ultra login and no API key source at CLI launch, strips inherited provider settings, disables Claude host tools and settings sources, and retains Pi's tool permissions. It does not enforce a billing cap. Unlike the tool-free calibration, the interactive bridge maintains its own Claude transcript mirror. Treat both histories as sensitive. Cross-provider switches disclose active conversation and tools to the new provider and can invalidate caches. The TUI asks first; cycling cannot cross providers. Explicit CLI/RPC selection is authorization. The bridge uses the bare 200k model, not `[1m]`; switches to a smaller window are refused if estimated usage is unknown or already at the destination compaction threshold. Compact on the existing model first if necessary. `/btw` remains OpenAI-only. Offline controls use a scripted CLI, not live Fable tool calls.

Native `pi --session` restores the policy from the installed extension, not from launch arguments. Incompatible or unmarked histories are refused **while the extension is present**. Use a fresh session for a policy upgrade. A transcript is not an executable policy: an unmanaged binary, `--no-extensions`, a removed/broken extension or another agent directory can still replay a transcript without these protections. Do not open managed sessions that way or assume that removing the extension makes old sessions safe. Pi can restore built-in tools from history. No extension can enforce its own presence before Pi starts. This is workflow policy, not a sandbox.

Writer roles can edit without confirmation per file. Shell and model-requested delegation require approval. Workers receive a fresh contract and named scope; Engineer, Frontend and Tester can write, but no worker receives a shell. Read-only workers inspect. Review the actual diff and evidence. The explicit host command interface, other extensions and humans are outside the model tool gate. Start with a reversible slice in a disposable working tree. Keep a [repository checkpoint](MEMORY.md).

## Long sessions and noisy commands

[Baseline measurements](benchmarks/README.md#automatic-output-and-recovery-baseline) support two independent options in the native extension. Both default off. Changing either changes the managed policy: start a new session. Neither module makes model requests, installs an index, rewrites earlier transcript entries or loads in delegated workers. Pi's usual summary requests and ordinary follow-up turns still cost capacity.

- **Capture** (direct roles with Bash): the ordinary approved `bash` invocation needs no wrapper. Above 16 KiB, show a bounded preview with exit status, first and last text and sampled diagnostics. `output_page` searches the combined streams by literal terms or pages by zero-based UTF-16 offset. A search returns total non-overlapping matches and a continuation when needed. An omitted match is not evidence of success. Shell sequencing can still mask earlier failures. Unranged text `read`, `grep`, `find`, `ls` get the same treatment for the result Pi returned, **not** the entire underlying file. Explicit offset/limit requests, nested tools, denials, aborts, images and direct `!` commands are not filtered.
- **Storage:** smaller originals are retained in session result details, including in transcript exports. Native Bash spills stay in Pi's private temporary files; the session records the path and digest. Only an unedited receipt on the active branch with the original tool enabled can page it. Missing or changed files fail visibly. Non-private, oversized (>16 MiB), failed or unsupported spills fall back to Pi's normal result, not a fabricated full copy. Treat transcripts and temp files as sensitive. A receipt is not a permanent archive.
- **Recovery** (direct roles): Pi still compacts normally. Up to 6,000 characters of earlier user text including labels are projected in order. Above that, a warning and bounded keyword matches from the latest 256 folded user entries replace full replay. `recall` searches compacted user and assistant text, inspection results and Bash previews by literal on the current branch. To recover hidden output, find its `output_page` receipt first. No thinking blocks, custom entries, sibling search or context-edited originals. Forked histories can include shared ancestors. A reminder can omit a correction or repeat revoked instructions: verify current authority against the [repository record](MEMORY.md).

## Side questions

With `programs.pi-harness.btw.enable`, Home Manager links the pinned [btw-pi 0.4.0](https://github.com/EgorYolkin/btw-pi) at `.pi/agent/extensions/btw.ts`. Pi discovers it at startup, including ordinary `pi --session` restores. After activation, use `/reload` in an idle existing session or restart. It does not load with `--no-extensions`.

`/btw What is SIGPIPE?` runs while the main task continues. `/btw cancel` cancels just that question. One at a time. Include your own context: the separate request receives neither the main conversation nor its tools. The card is saved in the session, not added to the main model's context. Each question uses subscription capacity. The Nix patch uses Pi's authenticated registry with minimal reasoning, no provider retries, a 1,200-token output limit, and separate session usage reporting. Only the registered OpenAI subscription models are enabled. Auto-loading alone makes no request.

## Choosing the delegation backend

- **Portable**: `pi-subagents` 0.90.0. Use a scoped `/subagents-steer <run-id> ...` to update a running worker. The approved tool input is `agent`, `task`, optional `async`. No arbitrary launch options. This remains the default.
- **Herdr**: `pi-herdr-agents` 3.12.1 plus Maestro 0.1.2. Requires an actual Herdr environment for Lead, configured for the legacy CLI backend, tested in Herdr 0.9.5. The approved input is `agent`, `name`, `task`. Switch to the worker's real Pi pane and talk directly. The worker must write the report as **assistant text first**, then call `subagent_done`. A bare completion can close the pane and leave the lead with no output. The host may nudge the worker to finish, creating another model request. The parent command `/subagent` can itself cause lead inference. Use the ordinary Herdr Pi state integration; the module does not install a second copy. No silent fallback outside Herdr. This is a personal option, not the portable default. Don't rely on restoring an interrupted worker via bare `pi --session`: a pane worker also needs the child runtime and launch identity. Ordinary restored workers without that identity are refused. No peer-to-peer messaging or automatic recovery guarantee. Do not assume portable concurrency or spawn limits apply to this backend.

Both backends are pinned, not mutable npm installs. See `tests/test_native.py`, `tests/test_steering.py`, `tests/test_todos.py`. The optional `tests/panes.py` must run only inside a **disposable** Highwind `--sandbox --herdr --no-attach` home with no login, never against an existing server. Pass the absolute `.#native-herdr` output, `extensions/low-verbosity.ts`, and `lib/` as its three arguments. It installs fixture files in the throwaway home, substitutes loopback providers and simulates an approval. The check is not part of a normal build.
