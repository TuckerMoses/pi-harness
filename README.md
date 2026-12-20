# pi-harness

A Nix-built role launcher and trial runner for Pi 1.10.0 on x86_64 Linux. It does not replace `pi`, install packages into the user profile or run inference during a build. This is an experimental checkout, not an activated fleet.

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

## Entry points

An unqualified request is routed locally without a model call. `front`, `lead`, `code`, `research` and `review` are aliases. Add `--trusted` to launch in a trusted terminal with your existing Pi OpenAI login, e.g. `pih --trusted code 'Fix the parser'`. `pih --trusted code --continue` resumes in the role's directory for this working tree. This is **host access**, not containment. Project Pi resources, ambient extensions and MCP are disabled; ordinary instruction discovery remains enabled. Model and effort are startup choices, not immutable restrictions inside an interactive session. Do not use an untrusted checkout. `--offline` disables background checks, not inference.

`pih/profiles.json` is the model and role registry. Capabilities resolve into tool lists before startup. Only enabled packages are loaded. The model alias can be replaced by a provider/id, with exact catalog and OAuth checks before a live launch. Profiles other than the verified OpenAI route are preview-only. `--package ponytail` appends the pinned skill as a prompt, not its dashboard extension. The delegation packages conflict and cannot be combined. A declared `children` list describes the intended assignment policy, not a running agent. **Live delegation, browser, standalone User and Claude lanes are gated**, not silently downgraded to another provider or given unrestricted tools. A plain lead is a planning session until delegation is enabled.

The intended team: lead coordinates; architect decides interfaces; scout finds evidence; engineer and frontend implement; tester tries to disprove the change; reviewer independently assesses it; researcher compares sources. Only frontend may request a fresh User. A review must not inherit source, private implementation hints or prior conversation. Test the User on positive and negative controls across Mini, Sol and Astra. Only lead, architect and frontend currently need the Astra/Fable comparison. No Sonnet or Haiku runs by default.

## Trials

[Benchmark protocol and results](benchmarks/README.md). Plan a paired comparison without spending anything:

```sh
pih compare engineer --add-package ponytail --repeats 2
```

Adding `--execute 1` runs **at most one new trial** in the live one-shot Engineer adapter. Rerun the same command to advance. Changing the build, inputs, repetition or profile can create new identities. Never infer subscription usage from tokens. Do not enable Claude based on a historical balance; Claude Code's [status line](https://code.claude.com/docs/en/statusline) provides rate-limit windows only after an API response. No generic API key fallback. No credentials belong here.

Use the Nix module or package from an explicitly pinned downstream revision. Keep local account paths, personal instructions, login, service activation and private results in the machine layer; do not embed them in this repository.
