# Working with native roles

Complete the [native setup](NATIVE.md) first. Use a trusted, disposable or version-controlled working tree. Check `git status` and protect unrelated work. Start with one reversible slice:

```sh
pi --role lead 'Plan a CSV import with row-level errors. Propose acceptance tests and files. Wait before editing.'
# Or start one direct role instead of a coordinator:
pi --role engineer 'Implement the agreed parser in src/import.py only'
pi --role review 'Review src/import.py against the import contract'
pi --role front 'Build the import error table with a keyboard path'
```

1. Agree on the contract, paths, stop condition, allowed commands and what must not change. Keep one writer at a time. That is a workflow rule, not a filesystem lock.
2. Inspect all arguments in permission dialogs. Approve once, not for the session. A normal delegation names one local worker and a task, with optional `async` on the portable backend or a required `name` on Herdr. Reject launch overrides or inherited conversations. Shell commands can access the host; inspect scripts and dependencies before approving.
3. For direct feedback, use `/subagents-steer <run-id> …` or the worker's Herdr pane. A receipt is not proof of compliance.
4. Give Tester the contract without Engineer's rationale. Have the lead run a red/green check with approval. Give Reviewer requirements and changed paths, not the author's justification. Confirm findings yourself. Fresh model contexts still share the working tree.
5. Check `git diff`, untracked files and test output. Record the latest [checkpoint](MEMORY.md). Resume the coordinator from the same directory with `pi --session PATH`; this does not recover running workers.

## Why these roles

The [calibrations](benchmarks/README.md) are small, not independent holdouts. Workers have `read`, `ls`, `find`, `grep`; only Engineer, Frontend and Tester also have `edit`, `write`. Workers cannot delegate. Direct writers and the coordinator can request shell execution. With [expanded roles](NATIVE.md#expanded-roles), General can also implement changes, and all direct specialists and Herdr workers can request reviewed shell checks. Portable workers have no shell. Inspection assignments are behavioral constraints, not filesystem isolation. Only the coordinator loads a [delegation backend](NATIVE.md#choosing-the-delegation-backend).

The table describes the OpenAI preset and historical evidence. The [Claude preset and persistent overrides](NATIVE.md#permanent-role-defaults) change selection, not authority. Use `/role model list` for effective defaults.

| Role | OpenAI preset | Why / limit |
| --- | --- | --- |
| Coordinator | Astra high | Integration and scope decisions. Only 1/3 historical proposal choices matched. Require human acceptance. |
| Architect | Astra high | Consequential interface decisions. Only a basic structured-output check. |
| Frontend Designer (`frontend-design`) | Astra high | Layout, visual and interaction specifications. No code edits. |
| Frontend Architect (`frontend`, `frontend-architect`) | Astra high | Owns code, state and integration. Shares offline Modern Web Guidance and the optional operator guide with Designer. |
| Engineer | Sol medium | Passed two adapted coding tasks and independent changelog tests. Ponytail used ~49% more tokens without an extra pass. |
| Tester | Sol medium | Caught five seeded regressions and a subject-only marker error in two Fable implementations. |
| Reviewer | Sol high | 2/3 exact blind checklist reviews. Advisory findings only. |
| Scout | Luna low | Two basic qualification passes. Use native grep first for known terms. |
| General / Researcher | Sol medium | Not separately qualified. Local sources only by default. |
| Frontend User / deliberate verifier | Astra high / Sol low | Different jobs. On one Shopping workflow only explicit verification with Sol or Astra caught a silent cart failure. |
| UI inspector | Astra high | Separate interaction inspection with accessibility references. Not an accessibility certification. |

Fable matched 3/3 historical proposals standalone and 2/2 completed through Pi, with a separate startup failure. Both coding routes passed upstream but missed the independent regression. Fable remains optional. Use `/role model ROLE MODEL EFFORT` for persistent local defaults. A session-only `/model` change does not promote a default.

## Independent UI review

Use `.#pi-bench-browser` or `programs.pi-harness.browser.enable`. Stage a **reviewed public static export**, not a repository, service URL, real user data or session. Give the goal, not the expected route or result. Preview by default; `--execute 1` authorizes one episode of up to eight model requests.

```sh
pi-bench observe 'Find the return policy' --site ./public-demo
pi-bench verify 'Save a favorite and find it again' --site ./public-demo --frames ../review-images --execute 1
pi-bench inspect-ui 'Inspect keyboard hints and visible errors' --site ./public-demo --execute 1
```

A private browser gets a frozen asset snapshot. A fresh tool-free Pi RPC process uses the ordinary Pi login and receives the goal, 800×480 images, and an accessibility tree only for `inspect-ui`. It can request clicks and observations, not arbitrary code, URLs, typing or scrolling. Visible content **is sent to the provider**. Scanning is not a privacy guarantee. Review optional local PNGs and independently verify persistence. Unsupported interactions are inconclusive. See [snapshot constraints](browser/README.md).
