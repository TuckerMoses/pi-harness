# Ordinary Pi, managed roles

Experimental, for trusted projects on Pi 1.10.0. Use the regular `pi` binary and the regular Pi home. No new launcher, login copy or second session index. External classification is opt-in. The model reads project instructions and can edit real files. **Do not enable on an unreviewed Pi installation or an untrusted checkout.**

## Home Manager

Pin this flake, import `inputs.pi-harness.homeManagerModules.default` and provide the matching Pi package once (the module does not replace an existing `pi`). Example:

```nix
programs.pi-harness = {
  enable = true;                    # no CLI or second agent directory
  # bench.enable = true;            # optional standalone pi-bench
  native.enable = true;
  native.backend = "portable";      # or "herdr" on a compatible machine
  # native.autoMode = true;         # opt in to subscription review of shell/delegation asks
  native.router = "local";          # or "gemini" / "openai"; see disclosure below
  # native.fable = true;          # optional, see subscription requirements below
  native.capture = true;            # optional; preview noisy native results
  native.recovery = true;           # optional; current-branch history after compaction
  lowVerbosity = true;              # optional; reasoning effort is independent
  betterRender = true;              # optional; text-only Markdown and code blocks
  tidy = true;                      # optional; group calls and fold settled turns
  # foldReads = true;               # lighter alternative to tidy, not an add-on
  btw.enable = true;                # optional; contextual, tool-free side thread
};
```

Review collisions before activating: `.pi/agent/agents`, `.pi/agent/extensions/{pi-harness,subagent/config.json,pi-permission-system/config.json}`, optional `extensions/{low-verbosity.ts,fold-reads.ts,pi-tidy,pi-better-render,pi-btw}` and `herdr-agents/config.json`. Do not load a second delegation plugin. With optional `team.references`, Home Manager appends exact document links to a Home Manager **text** `AGENTS.md`; supply only non-secret documents. An optional `project.frontendDesign` is disclosed in Frontend instructions. Store paths are world-readable. Do not put account state in Nix.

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

`/role` displays the role. `/role scout` pins Scout before the first prompt or while General is provisional. Once assigned, a role is fixed: a follow-up cannot silently escalate a Reviewer to a writer. For different work, start a **new session**. The default local route sends the prompt to the heuristic in a short-lived Python process over stdin, not to a separate model. All routes use the same local role registry, permissions and circuit breaker. A coordinator alone lazily loads the selected delegation backend. The role entry in the active branch binds workspace and generated policy revision. The main role checks Pi's provider type and catalog before selection. This is not a spending guarantee.

### Optional Decisions routing

Set `programs.pi-harness.native.router` to `"gemini"` ([Gemini Decision 2](https://ai.google.dev/gemini-api/docs/decisions)) or `"openai"` ([GPT-6 Luna Decisions](https://developers.openai.com/api/docs/guides/decisions)). Use the corresponding **one-line** `~/.config/pi-harness/gemini.key` or `~/.config/pi-harness/openai.key`, owned by you, mode `0600`, in a private directory. No symlinks or hard links. Never put a key in Nix, a prompt, CLI arguments, or a repository. Don't export a general provider key. Both use Pi's native classifier registry, not `/model`; Pi 1.10.0 has an OpenAI transport but needs a small direct Google adapter. This does not configure Gemini chat, replace ChatGPT OAuth or use subscription login for Decisions. The key is read at request time and not exported to child processes. Same-user code can still access the file.

**Until a role is assigned, each ordinary idle user turn sends the new text prompt to the selected API.** This includes pasted or piped text. Each request can also include up to four recent, still-visible user turns previously routed to that same provider on this branch, plus short standalone clarification questions (4 KiB combined history limit). The router matches original input by digest rather than re-sending expanded commands. It does not attach tools, workspace instructions, reasoning, side threads or summaries. After tool use or compaction it omits assistant questions. This is not a secrets filter. Check billing and data terms first; Google lists free-tier input as used for product improvement and paid-tier input as excluded. Use `--role` or `/role ROLE` **before** sensitive prompts. Assigned sessions, including explicit General, and workers bypass routing.

A valid General, unclear or low-confidence result starts **General (provisional)**, not a picker. It can answer, clarify and inspect, but cannot write, run a shell or delegate. Steering and extension inputs do not promote it. On the next eligible user turn it can graduate once to a specialist. That role's defaults replace General's unless you explicitly selected a model or effort. The branch remembers provisional status through resume. Only known choices with a valid distribution, confidence ≥0.8 and winning probability ≥0.6 can assign a specialist. The small [Gemini calibration](benchmarks/README.md#2026-12-21-first-prompt-routing) tested first prompts, not multi-turn accuracy. Some roles can write files without a prompt. Pin a read-only role when that matters.

One request per eligible turn, five-second timeout, no retries, alternate providers or keyword fallback. Images, CLI `<file>` attachments, prompts over 8 KiB, an invalid response or an API failure block the input rather than guessing. Select `/role ROLE` and resend, or restart with `--role`. Reported classifier usage is recorded separately (`kind: role`); missing receipts do not imply zero cost.

`/role` shows the active role and, when available, the latest classifier’s top choice, confidence, runner-up probability and latency. These diagnostics use the branch’s usage note, not a copy of the prompt. A manual choice can differ from the classifier’s recommendation. For Gemini choice questions, confidence equals the top probability. Upgrading the router code changes the policy fingerprint; use [session recovery](#session-recovery) to accept the updated policy. Switching **only** between Gemini and OpenAI leaves established roles valid. `tests/test_native.py` uses loopback responses to verify both wire formats.

### Session-only models and effort

`pi --role tester --model astra --thinking high` overrides Sol medium for this session. `--model` takes a registry alias (`astra`, `sol`, `luna`, optionally `fable`), model ID or `provider/id`. Omit `--role` for first-request routing. Overrides apply to the direct session only. Workers still have their own fixed defaults.

Between turns, open `/model` and press **Enter** on the exact model (`gpt-6.3-astra`, `gpt-6.2-sol`, `gpt-6-luna` or optional `claude-fable-5-2`). Pi's full picker can include other matches; unsupported changes are rejected. Check the managed role status, not just Pi's selection toast. Effort stays independent: `/thinking` or Shift+Tab adjusts it. A switch that cannot preserve effort is rejected. **Ctrl+S is Pi's separate explicit save-default action**, not necessary for selection. Normal selections never write defaults. The active branch remembers both choices, including changes after the last answer. `pi --session PATH` restores them; an explicit CLI override replaces just that field. A fresh session starts from the role defaults.

**Optional Fable.** Only enable `native.fable` after verifying included usage, capacity and disabled paid credits/overage. The opt-in registers only Fable 5.2 through the pinned bridge. It checks `~/.local/bin/claude` (≥2.1.321), first-party Max/Ultra login and no API key source at CLI launch, strips inherited provider settings, disables Claude host tools and settings sources, and retains Pi's tool permissions. It does not enforce a billing cap. Unlike the tool-free calibration, the interactive bridge maintains its own Claude transcript mirror. Treat both histories as sensitive. Cross-provider switches disclose active conversation and tools to the new provider and can invalidate caches. The TUI asks first; cycling cannot cross providers. Explicit CLI/RPC selection is authorization. The bridge uses the bare 200k model, not `[1m]`; switches to a smaller window are refused if estimated usage is unknown or already at the destination compaction threshold. Compact on the existing model first if necessary. `/btw` remains OpenAI-only. Offline controls use a scripted CLI, not live Fable tool calls.

## Session recovery

`pi -r` selects a saved conversation. `/session` shows its exact ID and path. A matching role and policy resume normally. For older histories, Pi keeps the transcript visible but pauses prompts and model tools until you confirm:

- **Changed policy or missing model record:** run the exact `/role recover ROLE` shown in the status line. Only the saved role is eligible. Current policy is checked again, including login, tools and workspace. A saved model and effort carry over if supported; a missing selection uses role defaults.
- **No role record anywhere in a trusted session:** `/role recover general` adopts it read-only. To intentionally resume as a writer, use `/role recover engineer` instead. This is not a role switch on a managed branch. No old messages are sent for classification.
- **Noninteractive recovery:** `pi --session PATH --role ROLE --adopt-role-for FULL_SESSION_ID`. Use the original working directory, exact ID and canonical role. Explicit `--model`/`--thinking` remain available for unavailable selections. The flag alone cannot grant access to other histories.

Recovery appends role and selection records, not a replacement transcript. Confirm `/role` and `/model` before prompting. No provider request is required just to confirm. Mismatched workers, workspaces, unsafe configuration and invalid role records remain blocked. For a different branch's role, use `/tree` to return to that branch. A worker still needs its original runtime. Keep a working session open while checking upgrades in a separate disposable session. A transcript is not an executable policy: an unmanaged binary, `--no-extensions`, a removed/broken extension or another agent directory can still replay a transcript without these protections. Do not open managed sessions that way or assume that removing the extension makes old sessions safe. Pi can restore built-in tools from history. No extension can enforce its own presence before Pi starts. This is workflow policy, not a sandbox.

Writer roles can edit without confirmation per file. Shell and model-requested delegation require approval, normally interactive. Workers receive a fresh contract and named scope; Engineer, Frontend and Tester can write, but no worker receives a shell. Read-only workers inspect. Review the actual diff and evidence. The explicit host command interface, other extensions and humans are outside the model tool gate. Start with a reversible slice in a disposable working tree. Keep a [repository checkpoint](MEMORY.md).

## Optional automatic approvals

`native.autoMode = true` registers the pinned [pi-automode 1.18.0](https://github.com/czottmann/pi-automode) review engine as an authorizer in the existing permission system. It does **not** install another independent gate, diagnostics tool, skill, model selector or mutable config. Direct OpenAI sessions use subscription `openai/gpt-6-luna` low for pending Bash and allowed worker requests. This includes headless sessions. The model doing the work, its effort and the workers' defaults do not change. Fable, child requests and other permission surfaces do not get automatic approval.

- `/automode status`, `/automode off` (manual approval), `/automode on`. New sessions and restarts use the configured default. Deterministic hard denials and existing role, path and workspace checks remain in force. This is not unrestricted mode or isolation.
- The reviewer receives the complete proposed tool input, loaded project instructions (up to 4,000 characters per file) and active-context user text and prior tool calls (estimated 4,000 tokens each for user and tool history). It does not include raw tool results. It does not use Gemini or OpenAI Decisions. Treat commands and their arguments as provider-visible. One fast review and, if requested, one structured review consume additional subscription capacity; supplied usage is recorded as `automode`. No automatic retry. Review quality and latency with a real account are not established by the scripted tests.
- For a short, direct reply like “sure,” the reviewer can also see the preceding OpenAI assistant’s closing question in a separate `precedingAssistantQuestion` field. This is untrusted context, **not** a permission grant. Only the user’s reply can authorize the proposed scope. Put the action, repository and target in one clear question. The harness requires one question, a single-line final paragraph (≤768 bytes) and an unchanged single-line reply (≤512 bytes). It skips ambiguous or unsupported formats, tool calls, thinking and injected replies. The pairing expires on new input, turn completion, tree changes or compaction. Missing context or an uncertain verdict can still mean a manual prompt.
- A valid allow releases the ask. A hard denial blocks. Ambiguity, missing review, soft blocks and provider failures leave the decision to the normal approval path (denied without an approver). If the adapter itself fails to load, managed work pauses rather than running without a gate. Explicit authorization requirements for commits, publication and deployment still apply. Do not rely on a model to catch every risky command.

## Terminal rendering and folding

`betterRender = true` uses the text components of [pi-better-render 0.6.1](https://github.com/JeffeyChou/pi-better-render). Assistant replies, including history, show highlighted code blocks with a language label instead of literal fences, a Copy button in fullscreen, formatted tables and text math. `/better-render status`, `off` and `on` control the display. The package omits the provider context hook, formula images, external TeX, Mermaid execution, dependency installation and font downloads. Original Markdown stays in the conversation and model input.

`tidy = true` uses [pi-tidy 0.14.2](https://github.com/Andy8647/pi-tidy) **instead of** `foldReads`. While running, calls group together and edits stay visible. After a run, intermediate text, thinking, tools **and diffs** fold into a summary with call and failure counts. Prompts and final answers remain visible. `/tidy turn` toggles the latest run, `/tidy turn N` an earlier one, and Ctrl+O expands tool details. Check diffs and failures before accepting work. `/tidy settings` can override the defaults in Pi’s writable settings; `collapseTurns: "off"` keeps grouped calls without folding the whole run. Tidy adds timing, outcome and message IDs as `pi-tidy:turn` metadata, not prompt text.

Both are opt-in and use private Pi UI interfaces. Test them on Pi upgrades. Neither changes the managed policy fingerprint. For a display-only change, use `/reload` between turns after activation; this reloads **all** extensions, so finish any side thread or worker first. For policy changes follow [session recovery](#session-recovery).

### Folding reads in the terminal

`programs.pi-harness.foldReads` collapses consecutive successful text inspections into a line like `3 reads · 1 search · ctrl+o to expand`. Counts are calls, not unique files. A single read keeps its path. Ctrl+O toggles the usual details, including after resume. Failures, images, edits and shell commands remain separate. This changes the display only, not the session file, model input or token use.

## Long sessions and noisy commands

[Baseline measurements](benchmarks/README.md#automatic-output-and-recovery-baseline) support two independent options in the native extension. Both default off. Changing either changes the managed policy: confirm recovery on older sessions. Neither module makes model requests, installs an index, rewrites earlier transcript entries or loads in delegated workers. Pi's usual summary requests and ordinary follow-up turns still cost capacity.

- **Capture** (direct roles with Bash): the ordinary approved `bash` invocation needs no wrapper. Above 16 KiB, show a bounded preview with exit status, first and last text and sampled diagnostics. `output_page` searches the combined streams by literal terms or pages by zero-based UTF-16 offset. A search returns total non-overlapping matches and a continuation when needed. An omitted match is not evidence of success. Shell sequencing can still mask earlier failures. Unranged text `read`, `grep`, `find`, `ls` get the same treatment for the result Pi returned, **not** the entire underlying file. Explicit offset/limit requests, nested tools, denials, aborts, images and direct `!` commands are not filtered.
- **Storage:** smaller originals are retained in session result details, including in transcript exports. Native Bash spills stay in Pi's private temporary files; the session records the path and digest. Only an unedited receipt on the active branch with the original tool enabled can page it. Missing or changed files fail visibly. Non-private, oversized (>16 MiB), failed or unsupported spills fall back to Pi's normal result, not a fabricated full copy. Treat transcripts and temp files as sensitive. A receipt is not a permanent archive.
- **Recovery** (direct roles): Pi still compacts normally. Up to 6,000 characters of earlier user text including labels are projected in order. Above that, a warning and bounded keyword matches from the latest 256 folded user entries replace full replay. `recall` searches compacted user and assistant text, inspection results and Bash previews by literal on the current branch. To recover hidden output, find its `output_page` receipt first. No thinking blocks, custom entries, sibling search or context-edited originals. Forked histories can include shared ancestors. A reminder can omit a correction or repeat revoked instructions: verify current authority against the [repository record](MEMORY.md).

## Side questions

`programs.pi-harness.btw.enable` links [pi-btw 0.11.0](https://github.com/dbachelder/pi-btw) at `.pi/agent/extensions/pi-btw`. Restart Pi after upgrading; don't load another `/btw` extension.

- `/btw Why did that fail?` opens a parallel side conversation from a snapshot of the active main context. Continue in its composer or with `/side`. Alt+/ switches focus; Escape interrupts a side answer or dismisses the overlay. Use `/btw:new QUESTION` for a fresh snapshot, `/btw:tangent QUESTION` without the conversation, `/btw:clear` to reset. A tangent still has system instructions.
- Thread entries persist in the session file, including across resume. They are not main-model messages, even with `--save`. Only an explicit `/btw:inject` or `/btw:summarize` hands the thread or its summary to the main agent. Treat exported session files as sensitive.
- Unlike upstream, all side modes are **tool-free**: a separate Pi session does not inherit the main permission hooks. No extra provider/extension sources, SSH workspaces or retries. Use a supported OpenAI subscription model, not Fable. Side requests, summaries and compaction consume capacity; reported usage is attributed to `btw`. A new session ID and different tools and instructions mean shared prompt-cache hits are not guaranteed.

## Choosing the delegation backend

- **Portable**: `pi-subagents` 0.90.0. Use a scoped `/subagents-steer <run-id> ...` to update a running worker. The approved tool input is `agent`, `task`, optional `async`. No arbitrary launch options. This remains the default.
- **Herdr**: `pi-herdr-agents` 3.12.1 plus Maestro 0.1.2. Requires an actual Herdr environment for Lead, configured for the legacy CLI backend, tested in Herdr 0.9.5. The approved input is `agent`, `name`, `task`. Switch to the worker's real Pi pane and talk directly. The worker must write the report as **assistant text first**, then call `subagent_done`. A bare completion can close the pane and leave the lead with no output. The host may nudge the worker to finish, creating another model request. The parent command `/subagent` can itself cause lead inference. Use the ordinary Herdr Pi state integration; the module does not install a second copy. No silent fallback outside Herdr. This is a personal option, not the portable default. Don't rely on restoring an interrupted worker via bare `pi --session`: a pane worker also needs the child runtime and launch identity. Ordinary restored workers without that identity are refused. No peer-to-peer messaging or automatic recovery guarantee. Do not assume portable concurrency or spawn limits apply to this backend.

Both backends are pinned, not mutable npm installs. See `tests/test_native.py`, `tests/test_steering.py`, `tests/test_todos.py`. The optional `tests/panes.py` must run only inside a **disposable** Highwind `--sandbox --herdr --no-attach` home with no login, never against an existing server. Pass the absolute `.#native-herdr` output, `extensions/low-verbosity.ts`, and `lib/` as its three arguments. It installs fixture files in the throwaway home, substitutes loopback providers and simulates an approval or, with automatic review configured, a Luna review. The check is not part of a normal build.
