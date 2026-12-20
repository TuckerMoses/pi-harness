# Earlier supervised project launcher

**Historical experiment. Use [native Pi](NATIVE.md) for the current candidate.** A terminal host restoring plain `pi --session` cannot reconstruct this launcher's special arguments or agent directory. It can restore edit and shell tools without restoring the intended role or permission extension. Do not deploy the following as a host-managed auto-resume workflow.

Use `pih project` for a **trusted, disposable or version-controlled working tree**. It starts one coordinator, not an autonomous team. A session can edit files immediately. You approve individual delegations and shell requests, not individual edits. For read-only planning use `pih --team lead` instead. Plain `pi` is unaffected.

## Install and check

Pin this flake in your downstream configuration. Import `inputs.pi-harness.homeManagerModules.default` and configure Home Manager, for example:

```nix
programs.pi-harness = {
  enable = true;
  project.enable = true;
  team.instructions = config.home.file.".pi/agent/AGENTS.md".text; # or explicit non-secret text
  # team.enable = true;            # separate read-only planning profile
  # browser.enable = true;         # include Chromium and isolated static UI review
  # team.references = { policy = ./policy.md; }; # exact documents for on-demand reading
  # project.frontendDesign = ./design-guide.md;  # Frontend-only prompt reference
};
```

Documents go in the readable Nix store. Never supply secrets. The project profile has its own settings, agents, permission policy and login. After activation, sign in as the operator, choosing your OpenAI account, **not** an API key. Do not copy or symlink credentials. Sign in separately to `team` only if you want that mode.

```sh
pi --agent-dir "$HOME/.local/share/pi-harness/project" auth login openai
# add --no-browser for a remote terminal
pih map                  # configured project defaults, not benchmark baselines
pih doctor               # direct and managed project OAuth/catalog checks, no prompts
pih check                # offline regression and delegation controls, needs user namespaces
pih check browser        # optional: real browser and Pi, scripted loopback model
```

`doctor` checks both routes and exits nonzero unless both pass. The `project` line is the relevant one here. Neither a catalog listing nor a login check proves live model entitlement or remaining capacity. Check account limits separately. A launcher can refuse a locally interrupted model or provider; inspect `pih report` rather than trying to clear it by rerunning.

## First ten minutes

In the intended workspace, inspect `git status` yourself. Protect unrelated work. Start with one small, testable slice:

```sh
pih project 'Add a CSV import with row-level errors'       # preview only
pih --trusted project 'Add a CSV import with row-level errors. First propose the acceptance test and files. Wait before editing.'
# Or, for a bounded task, skip the coordinator:
pih --project --trusted code 'Implement the agreed parser in src/import.py only'
pih --project --trusted review 'Review src/import.py against the import contract'
pih --project --trusted front 'Build the import error table with a keyboard path'
# Omit the role for local routing. Explicit roles always win.
pih --project 'Fix the mobile navigation'
```

1. Agree on the contract, paths, stop condition, allowed commands and what must not change. Prefer a clean worktree. Keep **one writer at a time**. That is a workflow rule, not a filesystem lock.
2. In the permission dialog, inspect **all** arguments. Approve once (`Yes`), not for the session. A normal delegation names one local agent, a task with its scope, and `async`. Decline alternate models, tools, directories, chain/workflow requests, inherited conversation or other overrides. Press Esc to deny. An approved shell can access the host, including data outside the workspace; inspect scripts and dependencies before approving.
3. For a live async worker, `/subagents-fleet` → select the worker → `s` → Tab to choose delivery mode. A receipt is not proof the worker complied. `H` inspects. `pih --trusted pair 'Agree the import response shape'` is a **separate**, supervised Frontend → Engineer → Frontend conversation using the direct login and supplied evidence, not a message to busy siblings.
4. Ask Tester for a regression from the contract without the Engineer's rationale. Have the lead inspect changes and run a red/green check with approval. Give Reviewer requirements and paths, not the author's justification. Confirm each finding before acting. All share a working tree; fresh model context is not a blind filesystem.
5. Check `git diff`, untracked files and test output before accepting. Do not infer success from an agent's summary. To resume from the same directory use `pih project --continue` to preview, then `pih --trusted project --continue`. Direct project roles use e.g. `pih --project --trusted code --continue`. A changed managed policy or role requires a new session. This restores the matching lead transcript, not running workers.

## Why these roles

The [calibrations](benchmarks/README.md) are small, not independent holdouts. The choices below are deployment hypotheses, not a model ranking. All managed roles use the Permission System. Workers have Pi `read`, `ls`, `find`, `grep`; only Engineer, Frontend and Tester also have `edit`, `write`. Workers have **no shell or delegation**. Direct writer sessions and the coordinator can also request shell execution. Only the coordinator loads Nicobailon's `pi-subagents` (0.90.0). The current configuration targets two concurrent jobs, four launches per run and eight per session, fresh contexts, no nested workers, schedules, missions or Intercom.

| Role | Default | Why / limit |
| --- | --- | --- |
| Coordinator | Astra high | Budget the flagship for integration. Only 1/3 historical SWE-Lancer proposal choices matched; require human scope and acceptance. Nicobailon selected for tested child isolation and direct steering, not a quality score. |
| Architect | Astra high | Consequential interface decisions. Only a basic structured-output check; no architecture benchmark win. |
| Frontend | Astra high | Conservative allocation, not a measured implementation advantage. Offline Modern Web Guidance; optional operator design guide. Workers read the guides without shell. |
| Engineer | Sol medium | Passed two adapted coding tasks and the independent changelog tests. Ponytail added ~49% reported tokens across the pair without an extra pass; leave opt-in. |
| Tester | Sol medium | One independently generated suite detected all five seeded regressions and a subject-only marker error in two Fable implementations. Not general coverage. |
| Reviewer | Sol high | 2/3 exact blind checklist reviews. Advisory findings only. |
| Scout | Luna low | Two basic qualification passes. Native grep first for known terms; escalate ambiguous evidence. |
| General / Researcher | Sol medium | Cost-conscious defaults, not separately qualified. Local sources only; no public search provider by default. |
| Ordinary User / deliberate verifier | Luna low / Sol low | Different jobs. In one Shopping workflow every ordinary run missed a silent cart failure. With an independent-state instruction, Sol and Astra caught it; Luna did not. Sol used fewer reported tokens than Astra in that pair. |
| UI inspector | Astra high | Separate design/interaction inspection with an accessibility tree. Not an independent ordinary shopper or an accessibility certification. |

Standalone Fable matched 3/3 historical proposals and Pi/Fable 2/2 completed, with a separate startup failure. Both passed the upstream changelog suite but failed the independent test. A later Pi/Fable Tester timeout stopped both routes. No unattended Claude default, paid API fallback or claim of end-to-end team superiority. The benchmark and project launch paths are separate: use `compare` for one-axis experiments, not `--project` overrides. Pin and review registry changes in `pih/profiles.json` before promotion. LSP and codemode remain optional direct tools; web retrieval, persistent context plugins and alternate delegation are experiments, not silent additions to project sessions.

## Independent UI review

Use the browser-enabled package (`.#pih-work`) or Home Manager option. Stage a **reviewed public static export**, not a repository, service URL, real user data or session. The operator runs each job separately. Give the goal, not the expected route or result. The default is a preview; `--execute 1` authorizes **one episode of up to eight model requests**, not one request.

```sh
pih --project observe 'Find the return policy' --site ./public-demo
pih --project verify 'Save a favorite and find it again' --site ./public-demo --frames ../review-images --execute 1
pih --project inspect-ui 'Inspect the keyboard hints and visible errors' --site ./public-demo --execute 1
```

`--project` selects the managed login, not workspace context. Omit it for the direct Pi login. A private browser gets a frozen asset snapshot. A fresh tool-free Pi RPC process gets the goal and 800×480 images, plus an accessibility tree only for `inspect-ui`. It can request viewport clicks and observations, not arbitrary code, URLs, browser tools, typing or scrolling. No source, personal instructions, session history or implementation notes are intentionally supplied. Visible content **is sent to the model provider**. The current page can display anything in the export; scanning is not a privacy guarantee. Each result is an observation, not a state oracle. Review optional local PNGs and independently verify persistence. An unsupported interaction is inconclusive. See [snapshot constraints and tests](browser/README.md).

## Trust boundary

Use these profiles only for trusted work. The permission extension and named tools do not sandbox Pi, prevent every out-of-scope edit or filter all sensitive content. Shell approvals are powerful; path rules do not turn general text search into a secret filter. The launcher refuses common project-local configuration overrides, but repository instructions are still model input. Commands, terminal input, Pi sessions and subagent records can contain private data. No untrusted repositories, autonomous publishing, production credentials, automatic billing guarantees or default web access. Keep a manual recovery path via stock Pi.
