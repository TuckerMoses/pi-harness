# Ordinary Pi, managed roles

Experimental, for trusted projects on Pi 1.10.0. Use the regular `pi` binary and the regular Pi home. No new launcher, login copy or second session index. External classification is opt-in. The model reads project instructions and can edit real files. **Do not enable on an unreviewed Pi installation or an untrusted checkout.**

## Home Manager

Pin this flake, import `inputs.pi-harness.homeManagerModules.default` and provide the matching Pi package once. The module does not install or replace `pi`. If your profile does not already provide Pi 1.10.0, add `inputs.pi-harness.packages.x86_64-linux.pi` to `home.packages`. Example:

```nix
programs.pi-harness = {
  enable = true;                    # no CLI or second agent directory
  # bench.enable = true;            # optional standalone pi-bench
  native.enable = true;
  native.backend = "portable";      # or "herdr" on a compatible machine
  # native.autoMode = true;         # opt in to subscription review of shell/outside-path asks
  # native.expandedRoles = true;    # writable General and more shell access; requires autoMode
  # native.sandbox.enable = true;   # agent shell commands under bubblewrap; requires autoMode, see below
  native.router = "local";          # or "gemini" / "openai"; see disclosure below
  # native.claude = true;          # selectable Claude models, OpenAI defaults
  # native.modelPreset = "claude"; # mixed defaults, includes bridge and benchmark; requires herdr
  # native.reviewClaude = true;    # disclose selected Claude context to the reviewer; requires autoMode
  # native.reviewer = "gemini";    # Gemini Decision 2 instead of Luna reviews actions; see below
  native.capture = true;            # optional; preview noisy native results
  native.recovery = true;           # optional; current-branch history after compaction
  native.todo = true;               # optional; visible task list (rpiv-todo 2.16.0), /todos, Ctrl+Shift+T collapses it
  # native.web = "exa";            # or "openai"; Researcher only, see disclosure below
  # native.memory = true;           # opt in to notes the agent keeps between sessions
  lowVerbosity = true;              # optional; reasoning effort is independent
  betterRender = true;              # optional; text-only Markdown and code blocks
  tidy = true;                      # optional; group calls and fold settled turns
  # foldReads = true;               # lighter alternative to tidy, not an add-on
  btw.enable = true;                # optional; contextual, tool-free side thread
};
```

Review collisions before activating: `.pi/agent/agents`, `.pi/agent/extensions/{pi-harness,subagent/config.json,pi-permission-system/config.json}`, optional `extensions/{low-verbosity.ts,fold-reads.ts,pi-tidy,pi-better-render,pi-btw}` and `herdr-agents/config.json`. Do not load a second delegation plugin. With optional `team.references`, Home Manager appends exact document links to a Home Manager **text** `AGENTS.md`; supply only non-secret documents. An optional `project.frontendDesign` is disclosed in Frontend instructions. For both options use tracked Nix paths (for example `team.references.guide = ./guide.md;`), not quoted host filenames that a sandboxed builder cannot read. Store paths are world-readable. Do not put account state in Nix.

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
pi 'Review the parser change'    # local heuristic → Reviewer (inspection)
pi --role engineer              # deterministic; use when scope matters
pi --role lead                  # coordinator with supervised delegation
pi --session /path/to/file.jsonl
```

`/role` displays the role. `/role scout` pins Scout before the first prompt or while General is provisional. Once assigned, only you can change it: `/role ROLE` between turns switches role, tools, model and effort together and keeps the conversation. A prompt, the router or a worker cannot, so a follow-up never silently escalates a Reviewer to a writer. A switch to another provider asks first, because the next request sends the conversation there, and then applies exactly the model and effort it named. A mistyped role changes nothing. The default local route sends the prompt to the heuristic in a short-lived Python process over stdin, not to a separate model. All routes use the same local role registry, permissions and circuit breaker. A coordinator alone lazily loads the selected delegation backend. The role entry in the active branch binds workspace and generated policy revision. The main role checks Pi's provider type and catalog before selection. This is not a spending guarantee.

### Optional Decisions routing

Set `programs.pi-harness.native.router` to `"gemini"` ([Gemini Decision 2](https://ai.google.dev/gemini-api/docs/decisions)) or `"openai"` ([GPT-6 Luna Decisions](https://developers.openai.com/api/docs/guides/decisions)). Use the corresponding **one-line** `~/.config/pi-harness/gemini.key` or `~/.config/pi-harness/openai.key`, owned by you, mode `0600`, in a private directory. No symlinks or hard links. The adapter checks the key file itself; you must also check the parent directory permissions and path. Never put a key in Nix, a prompt, CLI arguments, or a repository. Don't export a general provider key. Both use Pi's native classifier registry, not `/model`; Pi 1.10.0 has an OpenAI transport but needs a small direct Google adapter. This does not configure Gemini chat, replace ChatGPT OAuth or use subscription login for Decisions. The key is read at request time and not exported to child processes. Same-user code can still access the file.

**Until a role is assigned, each ordinary idle user turn sends the new text prompt to the selected API.** This includes pasted or piped text. Each request can also include up to four recent, still-visible user turns previously routed to that same provider on this branch, plus short standalone clarification questions (4 KiB combined history limit). The router matches original input by digest rather than re-sending expanded commands. It does not attach tools, workspace instructions, reasoning, side threads or summaries. After tool use or compaction it omits assistant questions. This is not a secrets filter. Check billing and data terms first; Google lists free-tier input as used for product improvement and paid-tier input as excluded. Use `--role` or `/role ROLE` **before** sensitive prompts. Assigned sessions, including explicit General, and workers bypass routing.

A valid General, unclear or low-confidence result starts **General (provisional)**, not a picker. By default it can answer, clarify and inspect. With `expandedRoles`, even provisional General can edit files and request shell commands. Neither mode can delegate as General. Steering and extension inputs do not promote it. On the next eligible user turn it can graduate once to a specialist. If that specialist uses another provider, the TUI asks first. If you cancel, or outside the TUI, General answers instead. That role's defaults replace General's unless you explicitly selected a model or effort. The branch remembers provisional status through resume. A specialist needs a valid distribution and winning probability ≥0.60. Confidence must reach 0.80, or at least 0.60 with a lead of 30 percentage points or more over another specialist. If General or Clarify is second, the original 0.80 confidence requirement applies. The small [Gemini calibration](benchmarks/README.md#2026-12-21-first-prompt-routing) tested first prompts, not multi-turn accuracy. Some roles can write files without a prompt. If you need inspection tools only, leave expanded roles off and pin Reviewer.

One request per eligible turn, five-second timeout, no retries, alternate providers or keyword fallback. Images, CLI `<file>` attachments, prompts over 8 KiB, an invalid response or an API failure block the input rather than guessing. Select `/role ROLE` and resend, or restart with `--role`. Provisional General already has a role, so only that prompt is refused and the next one is classified again. Reported classifier usage is recorded separately (`kind: role`); missing receipts do not imply zero cost.

`/role` shows the active role and, when available, the latest classifier’s top choice, confidence, runner-up probability and latency. These diagnostics use the branch’s usage note, not a copy of the prompt. A manual choice can differ from the classifier’s recommendation. For Gemini choice questions, confidence equals the top probability. Upgrading the router code changes the policy fingerprint; use [session recovery](#session-recovery) to accept the updated policy. Switching **only** between Gemini and OpenAI leaves established roles valid. `tests/test_native.py` uses loopback responses to verify both wire formats.

### Permanent role defaults

In an idle direct TUI:

```text
/role model list
/role model engineer sonnet medium
/role model reviewer opus high
/role model frontend-design astra high
/role model reset reviewer
/role benchmark plan
/role benchmark
/role benchmark results
```

Confirming a change or reset switches **the matching foreground role now**, including effort. It does not change the active role, another role's foreground model, running workers, or a different saved session. New sessions and newly started Herdr workers read the same private `~/.pi/agent/role-models.json` (0600, atomic replacement). This is a local override, not a Nix edit or a change to Pi's global default. Reset restores the configured preset. Supported default levels are low, medium, high and xhigh where available. Model and window checks run before switching. A concurrent edit invalidates the confirmation. Portable workers use static cards, so conflicting permanent worker overrides are rejected on that backend. Reset incompatible overrides before disabling a provider or changing backend. If an existing override blocks startup, use the indicated `/role model reset ROLE` in the direct TUI. Confirm each incompatible entry separately, then `/reload` between turns. This repair only removes that override; it does not switch models, unlock a session, resend prompts or change history. A saved session model that is no longer available, a malformed `role-models.json`, a link or unsafe file permissions each stop the session with one exact command that recovers it; see [session recovery](#session-recovery). A worker's model is checked when Lead starts that worker, so one unavailable worker model does not stop Lead.

The default `openai` preset keeps Astra/Sol/Luna. With `native.backend = "herdr"`, `native.modelPreset = "claude"` selects Opus 5.6 high for Lead, Architect and Frontend Architect (`frontend`); Sonnet 5.6 medium for General, Engineer, Tester and Researcher, high for Reviewer; Luna low for Scout. Frontend Designer (`frontend-design`) and the isolated Frontend User (`user`, `observe`) use Astra high. User has no project role or workspace context; use the [browser job](PROJECT.md#independent-ui-review). Its overrides require OpenAI. Routing or delegating to a different provider can disclose conversation or assignment content to that provider. No automatic provider fallback.

`/role benchmark` uses the current **role defaults**, not a temporary `/model` selection. It requires the mixed preset, `bench.enable` or `browser.enable`. [Scope, spending confirmation, resume and reports](benchmarks/README.md#role-benchmark).

### Model notes and edit counts

`modelNotes` in `lib/profiles.json` holds an optional short note per model name. The note for the model in use is added to the role prompt in direct sessions and Herdr workers, and changes with the model on the next turn. A model without a note gets the plain role prompt. Notes are advice: they do not change tools, permissions or the permission fingerprint. Portable workers do not receive them. Only Sonnet and Sol have one, taken from their vendors' guidance and not yet measured here.

`/role model list` ends with one line per model that has made `edit` or `write` calls: how many were tried, how many failed, and how many of those failures were followed by a successful edit of the same file before the turn ended. Invalid arguments count as a failure. Calls refused by a permission or role, aborted, or cut off by the output limit are not counted. Totals cover direct sessions and Herdr workers, not portable workers. `~/.local/state/pi-harness/edit-counts.sqlite` (0600) stores only model names and numbers. A locked, damaged or unwritable file never stops a turn: writing waits at most 200 ms, unsaved counts are retried while that session runs, and a damaged file stays until you delete it. Models get different work, so compare the rates with care.

### Session-only models and effort

`pi --role tester --model astra --thinking high` overrides the Tester default for this session. `--model` takes a registry alias (`astra`, `sol`, `luna`, optionally `opus`, `sonnet`, `fable`), model ID or `provider/id`. Omit `--role` for first-request routing. Overrides apply to the direct session only. Workers still have their own fixed defaults.

Between turns, open `/model` and press **Enter** on the exact model (`gpt-6.3-astra`, `gpt-6.2-sol`, `gpt-6-luna` or optional `claude-opus-5-6`, `claude-sonnet-5-6`, `claude-fable-5-2`). Pi's full picker can include other matches; unsupported changes are rejected. Check the managed role status, not just Pi's selection toast. Effort stays independent: `/thinking` or Shift+Tab adjusts it. A switch that cannot preserve effort is rejected. **Ctrl+S is Pi's separate explicit save-default action**, not necessary for selection. Normal selections never write defaults. The active branch remembers both choices, including changes after the last answer. `pi --session PATH` restores them; an explicit CLI override replaces just that field. A fresh session starts from the role defaults.

**Optional Claude.** Only enable `native.claude` (legacy `native.fable`) or the Claude preset after verifying included usage, capacity and disabled paid credits/overage. The pinned bridge registers exact Opus/Sonnet 5.6 and Fable 5.2 IDs. Pi 1.10.0 predates 5.6, so the bridge supplies display and capability metadata from the same family's 5.5 row, not a fallback model. The CLI and response checks use the requested ID. It checks `~/.local/bin/claude` (≥2.1.354 for 5.6; ≥2.1.321 for Fable), first-party Max/Ultra login and no API key source at CLI launch, strips inherited provider settings, disables Claude host tools and settings sources, and retains Pi's tool permissions. It does not enforce a billing cap. A wrong model, paid overage, a rejected usage limit or an error reply from Claude Code stops the request. The message says which one, with the limit and reset time if Claude gives them, but not Claude's own text, which can name the account. Unlike the tool-free calibration, the interactive bridge maintains its own Claude transcript mirror. Treat both histories as sensitive. Cross-provider switches disclose active conversation and tools to the new provider and can invalidate caches. The TUI asks first; cycling cannot cross providers. Explicit CLI/RPC selection is authorization. Opus and Sonnet 5.6 register a 1M window, Fable 200k. That the subscription serves 1M is not yet confirmed by a live request. `/autocompact` lists each model's window and compaction limit; `/autocompact opus 350k` sets one and `/autocompact opus reset` restores the default. The limit belongs to the model, not the role. File lists over 2,000 characters are dropped from compaction summaries. Switches to a smaller window are refused if estimated usage is already at the destination compaction threshold. Right after a compaction Pi has no usage figure, so twice its text estimate counts instead. Compact on the existing model first if necessary. `/btw` uses the session's own model. Offline controls use a scripted CLI, not live Claude tool calls or proof of entitlement.

## Session recovery

`pi -r` selects a saved conversation. `/session` shows its exact ID and path. A session resumes in its saved role, including after an upgrade. If the permission rules changed since, it continues under the **current** rules and says so in one line; an unclassified session stays unclassified. Only your own session does this, in its original directory: a worker keeps the rules it was started with. The permission fingerprint covers the generated rules, role capabilities and review options, not the build. A launch with a CLI API key remains blocked for the lifetime of that Pi process, including new sessions, session switches and tree navigation. Use subscription login instead. In the cases below, Pi keeps the transcript visible but pauses prompts, model tools and compaction until you act:

- **Missing model record:** run the exact `/role recover ROLE` shown in the status line. Only the saved role is eligible. Current policy is checked again, including login, tools and workspace. The role's default model is used. Explicitly recovering provisional General pins it to General with the **current** permissions (writable with `expandedRoles`). Subsequent prompts on that branch do not go to Decisions. To use a different role, start a new session.
- **No role record anywhere in a trusted session:** Choose `/role recover reviewer` for investigation, or `/role recover engineer` to resume as a writer. The suggested General is read-only under the default policy; expanded mode suggests Reviewer instead. This is not a role switch on a managed branch. No old messages are sent for classification.
- **Saved model no longer offered:** exit and run the exact `pi --session PATH --model MODEL --thinking EFFORT` shown. It names the role's default, or another enabled model if the conversation is too large for the default. Nothing switches by itself, because the next request sends the conversation to that model. If no enabled model is large enough, the message says so.
- **Role record from another version:** `/role recover ROLE` as for a session without a record. Nothing is read from the old record, so choose the role yourself. A record marked as a worker's stays blocked.
- **Lead outside Herdr:** the session opens and works as Lead without workers, and says that delegation needs Herdr. Open it in a Herdr terminal to delegate again.
- **Unusable `role-models.json` or `settings.json`:** the message says what is wrong and gives one command. It sets your file aside (`role-models.json.bad`, `settings.json~`) and restores the configured values. Copy back anything you still want, then `/reload` or resume.
- **Configuration activated while a session runs:** the old session keeps answering, but its role checks, new Herdr workers and automatic review stop, because the active permission files are no longer the ones it loaded. Run `/reload` between turns; the session continues in its role.
- **Noninteractive recovery:** `pi --session PATH --role ROLE --adopt-role-for FULL_SESSION_ID`. Use the original working directory, exact ID and canonical role. Use `--model` or `--thinking` to replace an unavailable selection. If the session has history but no saved selection, Claude recovery requires a context estimate below its compaction threshold. The flag alone cannot grant access to other histories.

A crash can cut the last line of a session file short. Pi skips that line and resumes from the one before it.

Compaction is a model's summary, not a record of what you decided. When it happens in the middle of a turn, the history and that turn go into one summary request, not two that can contradict each other. With `native.recovery`, your newest earlier messages (up to 6,000 characters, with no gaps) also stay in view verbatim, and the agent is told to search `recall` before it denies a decision or asks for it again. That is an instruction, not a guarantee.

Recovery appends role and selection records, not a replacement transcript. Confirm `/role` and `/model` before prompting. No provider request is required just to confirm. Mismatched workers, workspaces, unsafe configuration and invalid role records remain blocked. For a different branch's role, use `/tree` to return to that branch. A worker still needs its original runtime. Keep a working session open while checking upgrades in a separate disposable session. A transcript is not an executable policy: an unmanaged binary, `--no-extensions`, a removed/broken extension or another agent directory can still replay a transcript without these protections. Do not open managed sessions that way or assume that removing the extension makes old sessions safe. Pi can restore built-in tools from history. No extension can enforce its own presence before Pi starts. This is workflow policy, not a sandbox.

Writer roles can edit without confirmation per file. Shell and model-requested delegation require approval, normally interactive. Workers receive a fresh contract and named scope; Engineer, Frontend and Tester can write. No worker receives a shell by default. Review the actual diff and evidence. The explicit host command interface, other extensions and humans are outside the model tool gate. Start with a reversible slice in a disposable working tree. Keep a [repository checkpoint](MEMORY.md).

### Expanded roles

`native.expandedRoles = true` is a separate opt-in requiring `native.autoMode = true`. **General, including provisional General, gains edit, write and shell tools.** This applies to unclear prompts and recovered roles too. All direct specialists and Herdr workers can request shell checks. Reviewer, Architect, Scout and Researcher receive no edit/write tools; their inspection-only assignment is also passed to the reviewer. A shell can still change files: these assignments are not enforced by filesystem isolation. Use a disposable checkout for independent review. Tester still owns tests only. Delegation remains coordinator-only and browser evaluation is unchanged.

Herdr workers use their own fixed selection and a local approval gate. The reviewer sees a worker assignment, not operator consent; a verdict relying on explicit intent is refused, and nothing opens a dialog in a worker pane. Portable workers do not receive shells: their forwarded permission prompts do not provide the same original-call binding. `/automode off` restores manual review for that session, not every independent worker. Changing this option changes the policy fingerprint.

## Optional automatic approvals

`native.autoMode = true` registers the pinned [pi-automode 1.18.0](https://github.com/czottmann/pi-automode) review engine as an authorizer in the existing permission system. It does **not** install another independent gate, diagnostics tool, skill, model selector or mutable config. In direct OpenAI sessions the configured reviewer, by default subscription `openai/gpt-6-luna` low, judges pending Bash and paths outside the working directory. This includes headless sessions. The model doing the work, its effort and the workers' defaults do not change. Only expanded Herdr workers participate in automatic worker shell review. Claude sessions are not reviewed by default: actions that need approval are refused, never left waiting in a dialog, until you run `/automode off` to approve them yourself. `native.reviewClaude = true` explicitly enables **cross-provider disclosure to that reviewer (OpenAI or Google)** for Claude sessions, including eligible workers. Forwarded asks and other permission surfaces do not get automatic approval.

Review is for mistakes, not containment: an agent with a shell runs as you, and tests or builds it can edit run without review. The optional [shell sandbox](#shell-sandbox) limits what those can reach.

**Which model reviews.** `native.reviewer` picks it. The rules, hard denials and evidence are the same.

- **`"luna"`** (default): the package's two-stage review by OpenAI Luna, on the subscription. It writes its own reasons.
- **`"gemini"`**: one request to Google's paid Gemini Decision 2, with the key described under [routing](#optional-decisions-routing). **Google then receives** the command, recent messages, tool calls and project instructions listed below. It picks one of four categories: safe, approved, needs approval or dangerous. The action runs when safe and approved together reach 50%; in workers and inspection roles only safe counts. If dangerous is the most likely category, the action is blocked whatever the others add up to. A second question in the same request picks a refusal's label from a fixed list, such as “it deletes or overwrites existing work”. The label is shown to you and the agent and decides nothing. There is no fallback to Luna: without a usable answer within 15 seconds the action is refused as having no verdict. Each review records its category and scores in the session, without the command.

- **No review:** recognized read-only commands, builds and tests, plus `/nix/store` and `/tmp`. Expansions, assignments, `sudo`, redirects to other files and anything unrecognized are reviewed.
- **Launching or resuming a worker** needs no review either. The role, model, directory and `accept` checks, the permission rules and hard denials still apply, and each worker's own commands are reviewed in its session. File edits by a writer are not, as for any writer role. After `/automode off` the launch asks you. In a session whose model is not reviewed, launches are still refused.
- **Always refused:** credential files, including Claude's and GitHub's logins, and `.git` internals.
- **Only you:** saved Claude and Pi conversations, and file edits under `~/.pi` or `~/.claude`. These are refused with a note naming what is needed. Run `/automode off` to be asked in a dialog instead.
- Letting the reviewer approve outside paths needs a one-line patch to the pinned permission package (`nix/permissions.nix`), which otherwise reserves them for the operator.

- `/automode status`, `/automode off` (manual approval), `/automode on`. New sessions and restarts use the configured default. Deterministic hard denials and existing role, path and workspace checks remain in force. This is not unrestricted mode or isolation.
- The reviewer receives the complete proposed tool input, loaded project instructions (up to 4,000 characters per file) and active-context user text and prior tool calls (estimated 4,000 tokens each for user and tool history). It does not include raw tool results. Treat commands and their arguments as provider-visible. With Luna, one fast review and, if requested, one structured review consume additional subscription capacity; supplied usage is recorded as `automode`. No automatic retry. Review quality and latency with a real account are not established by the scripted tests.
- For a short, direct reply like “sure,” the reviewer also gets the preceding same-provider assistant’s closing question, paired with your reply in a separate `exchanges` field. This is untrusted context, **not** a permission grant. Only the user’s reply can authorize the proposed scope. Put the action, repository and target in one clear question. The harness requires one question, a single-line final paragraph (≤768 bytes) and an unchanged single-line reply (≤512 bytes). It skips ambiguous or unsupported formats, tool calls, thinking and injected replies. Missing context or an uncertain verdict means a refusal, not a prompt.
- **An approval outlives its turn.** The reviewer also gets your newest messages, up to 8 and 8,000 characters, even after a compaction, with the question each short reply answered. So “yes, go ahead” still covers its scope when a worker’s report starts the next turn. Pi records a digest of each message you send, and only messages matching one count; the list stops at the first message that does not match or does not fit, so no later correction is skipped. Words such as “stop”, “wait”, “cancel” or “don’t” in a later message drop every earlier question. The reviewer is told that an approval covers its named scope and not a repeat, but that part is a model’s judgment, not enforced.
- **Where a push goes.** For a Git command the harness reads the push URLs of the directories it names and gives them to the reviewer (`repositories`), without credentials. It answers only when the parsed command leaves no doubt: one leading `cd PATH`, `git -C PATH`, no subshells, expansions, wrappers or `git -c`. A remote changed by an earlier command shows its new URL. Approving a push to a repository by name means `origin`, not another configured remote.
- A review that takes longer than 100 seconds, or 45 for one of its two stages, refuses the action. After a timeout, interruption or provider failure the agent is told that there was no verdict and that it may repeat the same action once.
- **`/automode why`** shows you the last ten refusals in this session and the reviewer's reasons. They are kept in memory only. The agent never sees Luna's words or Gemini's scores. `[can be allowed]` marks those that `/automode allow` accepts while they are the latest.
- **`/automode allow`** approves the latest refused action once. A dialog shows the whole action first. The agent is then told to repeat it, which starts a turn if it is idle, and that call runs without a review. Tool, input and directory must be exactly the same. The approval ends when used, after 10 minutes, with the session, after `/tree`, a session switch or a fork, and with `/automode off`; a newer one replaces it. It also works in a worker's own pane, since you see and approve that exact action. It covers only the reviewer's refusals and missing verdicts, not safety blocks, permission rules, private files or harness configuration. If the latest refusal is one of those, it approves nothing: have the agent repeat the action you want, then run it again. A worker launch refused for its own arguments does not count as a refusal here, so check the action in the dialog.
- A valid allow releases the ask. A hard denial blocks. Ambiguity, missing review, soft blocks and provider failures refuse the action without opening a dialog. The agent continues without it or asks in its reply, and your answer counts at the next review. If the adapter itself fails to load, managed work pauses rather than running without a gate. Explicit authorization requirements for commits, publication and deployment still apply. Do not rely on a model to catch every risky command.

## Shell sandbox

**Experimental: do not turn it on yet.** A review found open gaps: a `login` command can still skip review or find another program than the one checked, conversations next to an explicit `--session` file stay readable, a linked `.git/hooks` can be replaced, and checkouts with a separate Git directory cannot commit.

`native.sandbox.enable` (default off, Linux only, requires `native.autoMode`) runs every agent `bash` command under bubblewrap, in direct sessions and Herdr workers. It does not change the permission rules, the review or the policy fingerprint, so saved sessions continue when you turn it on or off. If the sandbox cannot start, the command does not run; it is never retried outside.

```nix
native.sandbox = {
  enable = true;
  writable = [ "~/build" "~/.cache" ];     # besides the working directory, its Git data and /tmp
  hidden = [ "~/.config/rclone" ];         # besides the built-in list in extensions/sandbox.ts
  login = [ "~/scripts/publish.sh" ];      # may use the GitHub login
  outside = [ "home-manager" ];            # run outside the sandbox
};
```

- **Files:** everything is readable except logins and saved conversations, and read-only except the directories above. The home directory, or a parent of it, never becomes writable as the working directory. In a linked worktree the main repository's Git data is writable, its files are not. `~/.cache/pi` and the repository's `.git/hooks` stay read-only, because code there runs outside later; both are created if missing. A `writable` entry that is or passes through a symbolic link stops every command with a message: list the real path. A `TMPDIR` that is not writable is replaced by `/tmp`. The session in use and its session directory are hidden wherever they are.
- **Unavailable:** `sudo`, the desktop and D-Bus, Herdr, SSH and GPG keys, other processes, and tokens in the environment. The network, GPU devices and Nix daemon stay reachable.
- **GitHub login:** visible, read-only, for `gh`, `git push`, `fetch`, `pull`, `clone` and your `login` commands, alone or joined by `&&` with `cd` or other `git` commands. These find programs only in `PATH` directories that agent commands cannot write. Git over SSH does not work, because `~/.ssh` stays hidden.
- **Outside:** an `outside` command runs as you, but only as a single plain command, without a pipe, redirect, variable or second command. It runs only if agent commands can write neither the program nor any link that leads to it; otherwise it stays in the sandbox. Login and outside commands always go to review. A command that can run without review, such as `make test` or `nix build`, gains nothing from being listed. Write listed commands unquoted: `'~/scripts/publish.sh'` in quotes is another name.
- **Background processes** outlive their command, but later commands cannot see or stop them. Your own `!` commands and Pi's file tools are not sandboxed.
- The model is told what does not work and to name a directory it needs. Add that to `writable` yourself; there is no command to turn the sandbox off in a session.

Limits. This contains mistakes and unreviewed test code, not a determined attacker:

- **Writable files are not protected.** A Git hook or setting, a build script or a Nix configuration changed there runs outside when you, or an `outside` command, use it later.
- **Code that a push runs from the repository can use the GitHub login.** That includes existing hooks, and programs that its Git settings name, such as `core.hooksPath` or a credential helper. Test code can change those settings without review. Making `.git/hooks` read-only stops only new or changed hooks in that directory, for the repository of the working directory. The same goes for `fetch`, `pull`, `gh` and your `login` commands: approve one only if you trust what the repository runs.
- **The Nix daemon is reachable.** If your user is in Nix's `trusted-users`, code can ask the daemon to run a program as root.
- **The network is open**, including services on this machine and abstract sockets. Whatever a command can read, it can send.
- The hidden list covers known locations only. A login kept elsewhere is readable: add it to `hidden`, and keep none below a writable directory, where a command could move its parent.
- A single hidden file, such as `~/.claude.json`, becomes visible to a command that is **still running** when a program outside replaces that file. Hidden directories do not have this problem.
- Sockets in `/tmp` are hidden by name (Claude, tmux, X11, atuin, SSH agent), also where such a name is a link. Others there can be reached.

`tests/test_sandbox.py` runs real bubblewrap in a stand-in machine as part of the normal check. Only the `sudo` test needs a real machine and is skipped in the build.

## Terminal rendering and folding

`betterRender = true` uses the text components of [pi-better-render 0.6.1](https://github.com/JeffeyChou/pi-better-render). Assistant replies, including history, show highlighted code blocks with a language label instead of literal fences, a Copy button in fullscreen, formatted tables and text math. `/better-render status`, `off` and `on` control the display. The package omits the provider context hook, formula images, external TeX, Mermaid execution, dependency installation and font downloads. Original Markdown stays in the conversation and model input.

`tidy = true` uses [pi-tidy 0.14.2](https://github.com/Andy8647/pi-tidy) **instead of** `foldReads`. While running, calls group together and edits stay visible. After a run, intermediate text, thinking, tools **and diffs** fold into a summary with call and failure counts. Prompts and final answers remain visible. `/tidy turn` toggles the latest run, `/tidy turn N` an earlier one, and Ctrl+O expands tool details. Check diffs and failures before accepting work. `/tidy settings` can override the defaults in Pi’s writable settings; `collapseTurns: "off"` keeps grouped calls without folding the whole run. Tidy adds timing, outcome and message IDs as `pi-tidy:turn` metadata, not prompt text.

Both are opt-in and use private Pi UI interfaces. Test them on Pi upgrades. Neither changes the managed policy fingerprint. For a display-only change, use `/reload` between turns after activation; this reloads **all** extensions, so finish any side thread or worker first. For policy changes follow [session recovery](#session-recovery).

### Folding reads in the terminal

`programs.pi-harness.foldReads` collapses consecutive successful text inspections into a line like `3 reads · 1 search · ctrl+o to expand`. Counts are calls, not unique files. A single read keeps its path. Ctrl+O toggles the usual details, including after resume. Failures, images, edits and shell commands remain separate. This changes the display only, not the session file, model input or token use.

## Long sessions and noisy commands

[Baseline measurements](benchmarks/README.md#automatic-output-and-recovery-baseline) support two independent options in the native extension. Both default off. Changing either changes the managed policy: confirm recovery on older sessions. Neither module makes model requests, installs an index or rewrites earlier transcript entries. Recovery does not load in delegated workers; capture loads in Herdr workers. Pi's usual summary requests and ordinary follow-up turns still cost capacity.

- **Capture** (direct roles with Bash, and Herdr workers with a shell, so only with `expandedRoles`; portable workers have none): a worker pages only its own session. One started before its tool list included `output_page` keeps Pi's normal results, including after `/reload`. The ordinary approved `bash` invocation needs no wrapper. Above 16 KiB, show a bounded preview with exit status, first and last text and sampled diagnostics. `output_page` searches the combined streams by literal terms or pages by zero-based UTF-16 offset. A search returns total non-overlapping matches and a continuation when needed. An omitted match is not evidence of success. Shell sequencing can still mask earlier failures. Unranged text `read`, `grep`, `find`, `ls` get the same treatment for the result Pi returned, **not** the entire underlying file. Explicit offset/limit requests, nested tools, denials, aborts, images and direct `!` commands are not filtered.
- **Storage:** smaller originals are retained in session result details, including in transcript exports. Native Bash spills stay in Pi's private temporary files; the session records the path and digest. Only an unedited receipt on the active branch with the original tool enabled can page it. Missing or changed files fail visibly. Non-private, oversized (>16 MiB), failed or unsupported spills fall back to Pi's normal result, not a fabricated full copy. Treat transcripts and temp files as sensitive. A receipt is not a permanent archive.
- **Recovery** (direct roles): Pi still compacts normally. Your newest earlier messages, up to 6,000 characters including labels and with no gaps, are projected in order. If older ones do not fit, a note says so and points to `recall`; they are never replayed out of order, and your own messages reach the model unmodified. `recall` searches compacted user and assistant text, inspection results and Bash previews by literal on the current branch. To recover hidden output, find its `output_page` receipt first. No thinking blocks, custom entries, sibling search or context-edited originals. Forked histories can include shared ancestors. The replayed messages can omit an older instruction that still applies, and `recall` can return a revoked one: verify current authority against the [repository record](MEMORY.md).

## Web research

`native.web` gives **Researcher only**, direct or as a worker, `web_search` and `fetch_content` from the pinned [pi-web-access 0.49.0](https://github.com/nicobailon/pi-web-access). It defaults to `null`: local sources only. The value names the one search provider; if it fails, the search fails. Neither tool asks before it sends something.

- **`"exa"`** sends the query, result count and any date or domain filter to Exa's hosted search (`mcp.exa.ai`). No account or key, but it is rate limited. The package would use an `EXA_API_KEY` from Pi's environment, which can cost money, so searches are refused while one is set.
- **`"openai"`** sends the same to OpenAI, where GPT-6 Luna searches and writes the answer. It uses Pi's OpenAI login, or else `OPENAI_API_KEY`, and consumes that subscription or API credit. This is an extra model request per query.
- **Pages** are fetched directly, so each site sees your IP address and the URL. No cookies, login, JavaScript, reader service or proxy. Only `http` and `https`; loopback, private, link-local and tailnet (`100.64.0.0/10`) addresses are refused, also after redirects and again when connecting. Text is cut at 30,000 characters. Text extracted from a PDF is also saved under `pi-web-pdf` in the temporary directory.
- Researcher is told that web text is untrusted data, and to keep personal details, private project names, code and secrets out of queries. **That is an instruction, not a filter.** It can also read your files, so a hostile page could try to make it put their contents in a query or URL.
- The configuration is fixed in the Nix store; `~/.pi/agent/web-search.json` is ignored. Turning the option on or changing provider alters Researcher's policy fingerprint only: your own Researcher sessions continue under the new rules, a saved Researcher worker does not resume, and other roles are unaffected. `tests/test_web.py` uses loopback servers only.

## Long-term memory

`native.memory = true` lets the agent keep notes between sessions, for example your corrections, decisions and facts the code does not show. It decides by itself what to save. Off by default. No extra model requests and no search index. Turning it on changes the managed policy; your saved sessions [continue](#session-recovery).

- **Files:** `~/.local/state/pi-harness/memory/owner` holds notes for every project, and one directory per repository holds that project's notes, shared by all its worktrees. In your home directory, or outside a repository, there are only owner notes. Each note is one Markdown file with one fact, who said it or where it was observed, a date and optionally how to check it again.
- **Yours to change:** `/memory` lists the notes and their folders. Edit or delete files as you like; new sessions pick it up. A file that is not a valid note is skipped and counted. A repository that moves gets a new directory, so move its files along.
- **In the prompt:** one line per note, read at session start and after a compaction, at most 4 KB for both together. A note saved in between is not in that list yet. The agent reads the full text when it needs it. A save that does not fit is refused until notes are merged or deleted. If the files outgrow the limit anyway, the newest are listed and the prompt says how many are missing.
- **The `memory` tool** works without approval, in direct sessions of every role, including read-only ones. It writes only in those directories and follows no links. If you or another session changed a note, the agent gets the current text instead of overwriting it. The last 50 replaced or deleted versions per directory stay in `trash/`.
- **Workers** get neither the tool nor the notes.
- **Automatic review** never receives the list, the note text or the `memory` calls, so a note that claims your approval does not reach it.

What this does not protect against:

- **Wrong or planted notes.** The agent is told to save nothing from web pages or other outside sources, to verify a note before use and never to treat one as an instruction or approval. Nothing enforces that. A bad note reaches every later session until you delete it, so look at `/memory` now and then. The agent can also repeat a note in its own words, in a command or a question to you, and the reviewer sees those.
- **Secrets.** Common key, token and password formats are refused, and the refusal does not repeat them. Others pass, and the refused call itself stays in the session file. Notes go to the model provider with every request.
- **Other programs.** Anything that runs as you can read and change the files.

The note format and prompt come from `pi-memory-forge` and the secret patterns from `pi-hermes-memory`, both MIT; `extensions/memory.ts` carries their notice.

## Adding Pi packages

`programs.pi-harness.packages.directory = ../pi-packages;` (a path inside your flake; it need not exist yet) installs `pi-pkg`. Use it instead of `pi install`, which writes `settings.json` outside Nix.

```sh
pi-pkg add pi-context-view        # newest version, or NAME@1.2.3; run again to update
pi-pkg remove pi-context-view
pi-pkg list
```

- `add` shows the version, publish date, dependency count and install scripts, asks (not with `--yes` or without a terminal), then builds and runs `highwind-switch`, or `home-manager switch` if there is none. If a step fails it puts the package's files and their Git index entries back. It never commits; it prints the command. Npm packages only.
- Each package is one directory with an exact version (`package.json`) and npm's lock file, whose hashes are the pins. `pi-pkg` touches only those two files. `remove` deletes the directory only if that leaves it empty. Install scripts never run. Copies of Pi's own libraries are dropped from the lock. A dependency without a hash is refused.
- The build starts Pi once in the Nix sandbox with the new package and every extension Home Manager links. Pi will not start at all if an extension fails to load or two register the same tool or flag, so such a package is refused.
- Before `add` switches, it also loads the extensions Home Manager does not link: those you placed in `~/.pi/agent/extensions` or added through Pi's settings. They run where they are, with an empty home and none of your environment, and no session starts. A clash is refused, and so is a set that cannot be checked, such as a package in the settings that is not installed. If one of your extensions only fails because the home is empty, use `--no-switch` (which only warns) and switch yourself.
- If Pi still will not start, run `pi-pkg remove NAME`; it does not need a working Pi. If several packages broke at once, remove each with `--no-switch`, then switch.
- Extensions, skills, prompts and themes are linked under `.pi/agent`. Anything the package declares that cannot work is named in a warning.
- **Tools** work in direct sessions in every role, including read-only ones, and ask for permission like any unlisted tool. A package that registers a tool named like one of Pi's own (such as `read` or `bash`) or the harness's (such as `todo`, `recall` or `subagent`) is refused, even if you have that harness option off. Package extensions do nothing in workers. Packages are not part of a session's role record, so adding or removing one does not pause saved sessions.
- A package's code runs in Pi's process with your access. The permission rules cover the tools the model calls, not what the package does by itself. Review it first.

## Side questions

`programs.pi-harness.btw.enable` links [pi-btw 0.11.0](https://github.com/dbachelder/pi-btw) at `.pi/agent/extensions/pi-btw`. Restart Pi after upgrading; don't load another `/btw` extension.

- `/btw Why did that fail?` opens a parallel side conversation from a snapshot of the active main context. Continue in its composer or with `/side`. Alt+/ switches focus; Escape interrupts a side answer or dismisses the overlay. Use `/btw:new QUESTION` for a fresh snapshot, `/btw:tangent QUESTION` without the conversation, `/btw:clear` to reset. A tangent still has system instructions.
- Thread entries persist in the session file, including across resume. They are not main-model messages, even with `--save`. Only an explicit `/btw:inject` or `/btw:summarize` hands the thread or its summary to the main agent. Treat exported session files as sensitive.
- Unlike upstream, all side modes are **tool-free**: a separate Pi session does not inherit the main permission hooks. No extra provider/extension sources, SSH workspaces or retries. A conversation too large for the side model is refused with a suggestion. Side requests, summaries and compaction consume capacity; reported usage is attributed to `btw`. A new session ID and different tools and instructions mean shared prompt-cache hits are not guaranteed.
- **Model:** the side session uses the main session's model, OpenAI or Claude, and never falls back to another. `/btw:model PROVIDER MODEL API` picks another enabled model; `/btw:model clear` undoes it. Only a Claude session can ask Claude. Choosing an OpenAI model there sends the active conversation to OpenAI.
- **Claude:** a side question goes through the main session's bridge, with the same login, exact-model and overage checks. It runs in its own Claude Code session, so the main transcript and resume state stay untouched, even while the main answer is running. That session keeps its own copy of the conversation under `~/.claude/projects`, which `/btw:clear` does not delete. The first question of each side session sends the whole conversation again, so a long one uses noticeable capacity.

## Choosing the delegation backend

- **Portable**: `pi-subagents` 0.90.0. Use a scoped `/subagents-steer <run-id> ...` to update a running worker. The approved tool input is `agent`, `task`, optional `async`. No arbitrary launch options. This remains the default.
- **Herdr**: `pi-herdr-agents` 3.12.1 plus Maestro 0.1.2. Delegation needs a Herdr terminal: Herdr Core (used by the Herdr app) when `HC_TERMINAL_ID` is set, otherwise a classic Herdr pane. Tested with scripted providers in Core 0.1.22 and Herdr 0.9.5. On Core, workers are background terminals under the Lead's. The package cannot manage worktrees there, so the Lead creates them with Git. The approved input is `agent`, `name`, `task`, optional `model` and `thinking` for that launch only (role defaults stay unchanged; the choice is checked against the enabled catalog), and optional `accept` (below). Independent writers need separate Git worktrees. Switch to the worker's real Pi pane and talk directly. The worker must write the report as **assistant text first**, then call `subagent_done`. A bare completion can close the pane and leave the lead with no output. The host may nudge the worker to finish, creating another model request. The parent command `/subagent` can itself cause lead inference. Use the ordinary Herdr Pi state integration; the module does not install a second copy. No silent fallback outside Herdr: a Lead started or resumed there says it has no workers, and `/role lead` is refused. This is a personal option, not the portable default. Don't rely on restoring an interrupted worker via bare `pi --session`: a pane worker also needs the child runtime and launch identity. Ordinary restored workers without that identity are refused. No peer-to-peer messaging or automatic recovery guarantee. Do not assume portable concurrency or spawn limits apply to this backend.
  - **Running workers:** only the Lead, and only in Herdr, can control its own workers. `subagents_list` shows each one's ID, role, state and session file, including up to 20 that ended. `subagent_interrupt` pauses one: it presses Escape there, and the process and session stay. `subagent_cancel` ends one. None of these ask for approval.
  - **Resuming:** `subagent` with `resume` set to a worker's ID (or session file) and the same `agent` reopens its session with a new task. It passes the same checks as a launch. This also continues a paused worker, after `subagent_cancel`: the package's `subagent_send` works for persistent specialists only. The worker keeps its role, tools and directory, and starts on its last saved model and effort, which are part of what you approve after `/automode off`; a long task can push them out of the dialog's preview. Refused: a session this conversation did not launch, another role, a changed record, a session file with a second hard link, a model or effort that changed after the approval, changed permission rules, or a process that is still there (that last check covers a worker left by a crashed Lead on Linux only).
  - **A worker that cannot start** (wrong identity, changed rules, missing login) exits at once, and the Lead gets one result with the reason. A block later in a running worker, or in your own session, stays on the screen as before.
  - **A worker whose model request fails**, for example at a usage limit, also exits, even if you were typing in it. The Lead gets one result with the kind of failure, never the provider's own words, and can resume the worker later with its history. A failure after the worker has reported changes nothing. Pausing a worker does not end it.
  - **Upgrading with `/reload`** is safe while workers run: they finish and report under the build that started them, and new and resumed workers use the new launcher. The part that talks to Herdr is still the old build's until you quit and reopen Pi.
  - **Checking the result:** with `accept: {run, timeoutSec?}` (default 600 seconds, at most 3600), also with `resume`, the Lead's own Pi runs that command in the Lead's directory after the worker ends. Its exit status alone decides the `Check:` line above the report: `accepted`, `rejected` with the end of the output, or `error` after a timeout or failed start. `skipped` means that the worker failed, asked for help or was cancelled; `none` means that no check was requested. Bash runs it with `pipefail`, but `;` and `||` can still hide a failure. The Lead keeps working meanwhile, and the worker is listed as `checking`. The report waits for the check. Quitting, `/reload` or replacing the conversation stops the check and saves the report in its own conversation with `error`; only a crash loses it. There is no automatic retry.
    - Nobody reviews this command, so the launch is refused unless `bash` would run it as routine, by the same path rules. It is judged again just before it runs, and gives `error` if it would need review by then. A Git worktree outside the Lead's directory therefore cannot be checked this way, except below `/tmp`. `accept` needs automatic review and is refused after `/automode off`, and with `native.sandbox`, because the check would run outside the sandbox.
    - The command runs project code that the worker may have changed, like any test you run yourself. Other workers may be editing the same files at that time.
  - **Changed tests:** when a worker other than Tester changed test files, the result names them. This comes from its own successful `edit` and `write` calls in the whole saved session, matched by common test names and directories. Changes made by shell commands are not seen, and unusual names are missed.
  - **Test instructions, not enforced:** workers that edit are told to see a regression test fail on the old code and report that output, or to say that they did not. Engineer is told to report a test that looks wrong instead of changing it. The Lead is told not to count a regression test without that evidence, and to use Tester only for risky, clearly specified work. Nothing checks that they comply. A resumed worker does not get its card's instructions again, so repeat what matters in the task.
  - **Interrupting the Lead:** Escape does not stop its workers. A launch already sent to Herdr finishes and appears in the list; one still waiting for approval never starts. Reports do not use Pi's message queue, which Escape and Alt+Up empty and `/compact` leaves full. Each is added to the conversation once, in order of arrival (after its check, if it has one): at once, or when the current turn ends. One turn then reads all the new ones. After Escape, or a `/compact` that stops a turn, reports are still added but no turn starts until your next prompt, also after `/reload`, which keeps workers and their reports.
  - **Replacing the conversation:** after `/new`, a fork or a switch, running workers continue. A report that arrives later goes to the next conversation with a Lead, or is lost if Pi quits first. The original conversation then lists that worker as `ended without a report`, and can resume it.
  - **A slow Herdr Core:** if Core takes more than five seconds to answer a launch, the launch fails but its worker may still start. It is not in `subagents_list` and cannot be resumed. Check Herdr before you launch it again.
  - **Forks:** a forked Lead conversation can resume the original's workers.
  - **Two terminals:** opening the same Lead conversation in two terminals is unsupported.
  - **Upgrading:** the new tools change the Lead's fingerprint only. A saved Lead continues and says so; saved workers and other roles are unaffected.

Both backends are pinned, not mutable npm installs. See `tests/test_native.py`, `tests/test_steering.py`, `tests/test_todos.py`. The optional `tests/panes.py` must run only inside a **disposable** Highwind `--sandbox --herdr --no-attach` home with no login, never against an existing server. `PANES_CORE=1` instead starts its own Core server and refuses to run unless `/run/user` is hidden and `HOME` is `/tmp/test`, for example under `bwrap --unshare-all`. Pass the absolute `.#native-herdr` output, `extensions/low-verbosity.ts`, and `lib/` as its three arguments. It installs fixture files in the throwaway home, substitutes loopback providers and simulates an approval or, with automatic review configured, a Luna review. The check is not part of a normal build.
