# pi-harness

A Nix-managed environment and trial runner for Pi 1.10.0 on x86_64 Linux. Use **[ordinary `pi` for interactive work](NATIVE.md)**. Home Manager can add native role selection, permission checks and a choice of portable or Herdr workers without replacing Pi, its login or its settings file. `pih` remains available for comparisons, independent evaluation and the earlier launch experiments. Builds never run inference.

```sh
nix flake check                    # isolated, no subscription required
nix build
./result/bin/pih roles
./result/bin/pih 'Fix the mobile navigation'   # preview frontend
./result/bin/pih 'Build a recipe app'           # preview orchestrator
./result/bin/pih front                         # explicit role takes priority
./result/bin/pih compare lead --against fable  # compare profile definitions only
./result/bin/pih check                         # requires working unprivileged user namespaces
```

## Working on a project

After the [native setup](NATIVE.md), start `pi`, `pi 'Review the parser change'` or `pi --role engineer`. `pi --role lead` enables supervised delegation. `pi --session PATH` restores a compatible managed role. Edits are real host edits, not sandboxed. See [project memory](MEMORY.md), [benchmark results](benchmarks/README.md) and the [earlier role map](PROJECT.md#why-these-roles). The native backend does not use the launcher's separate agent directory. `pih doctor` checks legacy profiles, not native policy readiness.

## Legacy launcher and evaluation entry points

An unqualified request is routed locally without a model call. `front`, `lead`, `code`, `research` and `review` are aliases. Add `--trusted` to launch in a trusted terminal with your existing Pi OpenAI login, e.g. `pih --trusted code 'Fix the parser'`. `pih --continue` previews the latest non-team launch profile in this working tree without opening its transcript. `pih --trusted code --continue` resumes the newest matching Engineer session by exact file, with its original launch model, effort and package selection. The team requires `--team` again. A changed role definition, missing session or new override does not silently start another session. This is **host access**, not containment. Project Pi resources, ambient extensions and MCP are disabled; ordinary instruction discovery remains enabled. Model and effort are startup choices, not immutable restrictions inside an interactive session. Do not use an untrusted checkout. `--offline` disables background checks, not inference.

`pih/profiles.json` is the model and role registry. Capabilities resolve into tool lists before startup. Only enabled packages are loaded. The model alias can be replaced by a provider/id, with exact catalog and OAuth checks before a live launch. Interactive profiles other than the verified OpenAI route are preview-only. A blocked comparator pauses the entire batch before baseline inference. A model listed in the catalog can still be rejected by the account. `--package ponytail` appends the pinned skill as a prompt, not its dashboard extension. The delegation packages conflict and cannot be combined. A declared `children` list describes the intended assignment policy, not a running agent. A plain lead is a planning session. **Only managed planning and project leads have interactive delegation**. Browser review runs as a separate job; interactive Claude routing remains gated. The [calibration lanes](benchmarks/README.md) separately support blind User screenshots, [isolated Shopping journeys](benchmarks/shopping.md) and single-turn Fable document and changelog comparisons. `--package guidance` supplies the pinned offline search/retrieve skill to frontend only (no package runners or telemetry). `--package lsp` requires an appropriate language server and a trusted `lsp.json`. `--package permissions` without a policy is not sufficient protection.

The intended team: lead coordinates; architect decides interfaces; scout finds evidence; engineer and frontend implement; tester tries to disprove the change; reviewer independently assesses it; researcher compares sources. The operator starts a fresh User separately for Frontend. A usability review must not inherit source, private implementation hints or prior conversation. Test the User on positive and negative controls across Luna, Sol and Astra. Only lead, architect and frontend currently need the Astra/Fable comparison. No Sonnet or Haiku runs by default.

## Read-only team pilot

The Home Manager module can create a dedicated team profile. This does **not** grant or copy a login. Import `inputs.pi-harness.homeManagerModules.default` and set:

```nix
programs.pi-harness = {
  enable = true;
  team.enable = true;
  team.instructions = config.home.file.".pi/agent/AGENTS.md".text;
};
```

After the owner activates it, sign in using the account option, not an API key:

```sh
pi --agent-dir "$HOME/.local/share/pi-harness/team" auth login openai
pih --trusted --team lead 'Trace the API consumers and propose a migration'
```

`--team` is a separate, supervised planning pilot, **not** a sandbox. Use only trusted workspaces. The profile pins the Nicobailon plugin, proposes a maximum of two concurrent workers and eight launches per session, disables automatic schedules, restricts child definitions to inspection tools and asks for delegation approval. The package can still interpret project state; approve only a named local worker, fresh context, expected model, workspace and tool scope. Reject all overrides. For a running async worker, open `/subagents-fleet`, select a child and press `s` to steer it directly. No Intercom connection or nested User in the live profile yet. `--trusted front` remains a separate host editing session, not a browser.

## Isolated browser review

`nix run .#pih-work -- check browser` tests the optional browser-enabled launcher without inference. `observe` (ordinary User), `verify` (deliberate User) and `inspect-ui` (Frontend) accept an explicitly public static export, not a URL or a source tree. See [independent review](PROJECT.md#independent-ui-review) for invocation, limits and what reaches the provider.

[Browser smoke and independent control](browser/README.md) are opt-in Nix packages, not a role capability. They exercise one invented page in a private network namespace and return a PNG. No model, account, desktop session, project server or arbitrary URL is involved. Neither package is in the default launcher or its checks.

## Direct peer pilot

`pih pair 'Agree how the checkout should display prices'` previews a fixed Frontend → Engineer → Frontend exchange. With `--trusted`, supply **non-sensitive** backend evidence and explicitly approve each request. Two fresh, tool-free Pi RPC processes exchange only the response text, without lead inference. The frontend keeps its own context. Backend evidence is not automatically forwarded, but an answer can repeat it. No project files, instructions, automatic retries, attachments, nested workers or background queue. This is a separate discussion, not chat inside `--team` or `--project`. The operator sees each reply and its reported usage; the discussion is not stored as a benchmark. Don't put secrets in the command line or exchange.

The pinned Intercom broker works, but a busy non-interactive Nicobailon child sends an automatic refusal instead of showing its model the question. A broker receipt or even a reply is not sufficient proof of communication. The RPC pilot waits for the recipient's model response before advancing; an unanswered turn stops the exchange. `nix flake check` exercises this with real Pi processes and a scripted endpoint.

## Subscription readings

`pih limits codex` explicitly requests `account/rateLimits/read` from an installed [Codex app-server](https://developers.openai.com/codex/app-server/), over stdio, in a temporary directory. It does not start a thread. This is the Codex CLI's account, **not proof that Pi uses the same account**. It does not read either credential file directly. No account call runs during builds or ordinary previews.

`pih limits claude` reports an optional cached reading, never starts Claude, and never enables inference. An operator who already runs a Claude Code [status line](https://code.claude.com/docs/en/statusline) can pass just the two usage windows to `pih limits capture-claude` via `jq -c '.rate_limits | {five_hour,seven_day}'`. This command reads stdin and writes the two numeric readings locally. No hook is installed. The optional Home Manager `programs.pi-harness.usagePolicy` sets increasing `notify`, `review`, `pause`, `ceiling` percentages. The larger window utilization controls the advisory. Missing/reset readings and those received over five minutes ago are inconclusive. Even a newly received value can be cached upstream and doesn't cover separate model limits, concurrent consumption or usage credits. No automatic billing authorization follows from these readings.

## Trials

[Benchmark protocol and results](benchmarks/README.md). Plan a paired comparison without spending anything:

```sh
pih compare engineer --add-package ponytail --repeats 2
pih compare engineer --package ponytail --remove-package ponytail
pih compare review --effort medium --against-effort high --task review-c2
pih compare lead --package nicobailon --replace-package nicobailon=tintinweb
pih summary
```

Comparison flags change one axis at a time. A preview is not permission to run: tool packages without a live adapter are plan-only. Explicit `--task review-c1`, `review-c2` or `review-c3` selects an isolated two-turn, one-read MCP checklist instead of a tool-free prompt. `pih summary` groups benchmark usage and counts missing readings separately. `pih report` shows saved outcomes and usage without printing submitted code. `pih compare tester` previews black-box test writing. `pih crosscheck TESTER_ID ENGINEER_ID` revalidates a saved suite and applies it to a compatible changelog submission without inference. `--task monorepo-changelog-cli` selects the second task. Adding `--execute 1` runs **at most one new trial** in the one-shot adapter. `pih compare scout`, `pih compare review`, `pih compare architect` and `pih compare lead` preview synthetic capability checks. Rerun an identical executed batch to advance. Changing the build, inputs, repetition or profile can create new identities. Never infer subscription usage from tokens. Do not enable Claude based on a historical balance; Claude Code's [status line](https://code.claude.com/docs/en/statusline) provides rate-limit windows only after an API response. No generic API key fallback. No credentials belong here.

A failed or interrupted request stops fresh submissions on that provider (only that model for a confirmed unsupported-model error). Inspect `pih report`. After checking account usage and the cause, `pih acknowledge ID` marks that claim reviewed; it does not retry, erase the failure or reset account limits. Batches are mutually exclusive within one state directory. The batch limit counts new top-level inferences, not HTTP traffic.

Use the Nix module or package from an explicitly pinned downstream revision. Keep local account paths, personal instructions, login, service activation and private results in the machine layer; do not embed them in this repository.
