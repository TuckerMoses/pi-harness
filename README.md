# pi-harness

Nix-managed roles and reproducible evaluations for Pi 1.10.0 on x86_64 Linux. **Use ordinary `pi` for interactive work.** The [Home Manager module](NATIVE.md) adds local or [opt-in Decisions routing](NATIVE.md#optional-decisions-routing), permission checks and optional supervised workers to Pi's usual home. Pi owns login, settings, session files and resume. There is no separate interactive launcher.

```sh
# After the native setup, in a trusted working tree:
pi                               # choose the role locally from the first request
pi 'Review the parser change'    # Reviewer, inspection by default
pi --role engineer               # work directly
pi --role tester --model astra --thinking high
pi --role lead                   # coordinate supervised workers
pi --session /path/to/file.jsonl
```

An assigned role changes only when you run `/role ROLE`, which works mid-session. With Decisions enabled, unclear or general requests stay provisional until a specialist is identified or you pin `/role ROLE`. General is read-only by default. [Expanded roles](NATIVE.md#expanded-roles) opt into writable General and approval-gated shell checks for specialists and Herdr workers. After a policy change, your session [continues in the same role](NATIVE.md#session-recovery) under the current rules. Optional [automatic approvals](NATIVE.md#optional-automatic-approvals) use subscription Luna for shell and worker requests. [Rich Markdown, turn or read folding](NATIVE.md#terminal-rendering-and-folding) and [contextual `/btw` threads](NATIVE.md#side-questions) work in ordinary Pi.

Use [the Claude or OpenAI preset](NATIVE.md#permanent-role-defaults), `/role model list` and `/role model engineer sonnet medium` to manage defaults. The matching foreground role switches on confirmation; new Herdr workers pick up the change. `/role benchmark` confirms a [fixed 12-case screen](benchmarks/README.md#role-benchmark) and `/role benchmark results` shows the report location.

Between turns use `/model` and `/thinking` to change the current session without changing defaults. Use Enter to select; Ctrl+S explicitly saves a Pi default. See [native setup and limitations](NATIVE.md), [role map and workflow](PROJECT.md) and [project memory](MEMORY.md). Shell and file access are real, not sandboxed.

## Optional evaluation tool

`pi-bench` runs bounded evaluations, checks and reports, not interactive Pi sessions. The Claude preset references it privately for `/role benchmark`; adding the CLI to PATH is optional. Run the flake directly, install `packages.x86_64-linux.pi-bench` independently, or set `programs.pi-harness.enable = true` and `programs.pi-harness.bench.enable = true` in Home Manager. `browser.enable` instead includes the browser-enabled variant. Neither requires native roles. Builds and checks never request live inference.

```sh
nix flake check
nix run .#pi-bench -- check           # scripted controls; needs unprivileged user namespaces
nix run .#pi-bench-browser -- check browser
nix build .#pi-bench
./result/bin/pi-bench map             # base project profiles; see /role model list for live defaults
./result/bin/pi-bench roles           # benchmark role defaults
```

Use [the performance record](benchmarks/README.md) to interpret the results. Examples with `pi-bench` on PATH:

```sh
pi-bench compare engineer --add-package ponytail --repeats 2
pi-bench compare engineer --package ponytail --remove-package ponytail
pi-bench compare review --effort medium --against-effort high --task review-c2
pi-bench compare lead --package nicobailon --replace-package nicobailon=tintinweb
pi-bench compare tester
pi-bench summary
pi-bench report
```

Comparisons preview one changed axis at a time. `profiles[].tools` describes the profile, not the live tool surface. Check `adapter`: one-shot trials have no model tools, and a null adapter means plan-only. `blocked_models` lists unsupported provider routes, not current ledger pauses. `--execute 1` authorizes at most one new trial, **not** necessarily one provider request. An identical batch resumes from the private SQLite ledger at `$XDG_STATE_HOME/pi-harness/trials.sqlite` (default `~/.local/state/pi-harness/trials.sqlite`). Changes to the build, inputs or profile can create new trial identities. Results and submitted code stay local. `pi-bench crosscheck TESTER_ID ENGINEER_ID` revalidates compatible saved submissions without inference.

A failed or interrupted request stops new trials on that provider (only that model for a confirmed unsupported-model error). Review the failure and account usage before `pi-bench acknowledge ID`; this marks a claim reviewed without retrying, erasing history or resetting limits. A blocked pending comparator stops a batch before baseline inference, even if it falls outside the current execution budget. Saved submissions can still be graded offline during a provider pause. No generic API key fallback.

`summary` pools tasks and revisions by role, model, effort, packages and protocol. Use `report` for task-level comparisons. An interrupted trial can have reported tokens without a usable answer; missing usage is not zero. Never infer subscription balance from token counts.

## Independent evaluations

- [UI review](PROJECT.md#independent-ui-review): `observe`, `verify` and `inspect-ui` use an explicitly public static export. The [browser controls](browser/README.md) and [Shopping reference](benchmarks/shopping.md) are separate from the default native extension.
- `pi-bench pair 'Agree how checkout should display prices'` previews a fixed Frontend → Engineer → Frontend exchange. `--execute 3` requires non-sensitive backend evidence and separate approval for each request. Two fresh tool-free Pi RPC processes exchange response text only. An answer may repeat evidence. This is not a channel to existing workers or a scored trial.
- `pi-bench limits codex` requests `account/rateLimits/read` from the installed Codex app-server over stdio. This does not start a thread or prove Pi uses the same account.
- `pi-bench limits claude` reads an optional local cache, never starts Claude and never authorizes spending. An existing Claude Code [status line](https://code.claude.com/docs/en/statusline) can pipe `jq -c '.rate_limits | {five_hour,seven_day}'` to `pi-bench limits capture-claude`. No hook is installed. Optional `programs.pi-harness.usagePolicy` sets advisory `notify`, `review`, `pause`, `ceiling` percentages. Reset, missing or over-five-minute-old readings are inconclusive. Even fresh readings cannot rule out concurrent consumption, model-specific limits or overages.

## Migration

Remove the old planning/project profile options and `team.instructions` before enabling [native Pi](NATIVE.md). Review file collisions and use the normal Pi account. Do not copy logins or open legacy launcher transcripts as managed sessions. For existing native sessions, follow the [recovery prompt](NATIVE.md#session-recovery) after a policy upgrade. Existing benchmark records need no migration. Pin a reviewed revision; keep credentials, operator instructions and private results out of this repository.
