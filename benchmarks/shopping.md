# WebArena-Verified: a paired Shopping fault

An opt-in adaptation, **not** an official WebArena score. Task [431, revision 2](https://github.com/ServiceNow/WebArena-Verified/blob/6473f72db5dcefc97b5725b59e734504edc28a21/assets/dataset/webarena-verified.json) starts on three product tabs and asks for the cheapest per unit. The scripted reference uses the task's expected product, not a model deciding which to buy. It opens those tabs on [the actual Magento storefront](https://github.com/ServiceNow/WebArena-Verified/blob/6473f72db5dcefc97b5725b59e734504edc28a21/docs/environments/shopping.md) as a fresh guest. No account, checkout, payment or public storefront.

One disposable copy omits the cart controller's `save()` call. The expected POST endpoint, item and quantity, HTTP 200 and visible success message must be present on **all** arms. The independent check reopens and reloads the cart: one matching item, empty, one matching item. All three use fresh containers and profiles. A failed check invalidates the fixture. The upstream evaluator itself is not invoked; its request criteria alone would not establish persistence.

## Reproduce on x86_64 Linux

Requires rootless Podman support (subordinate IDs, host uid/gid mapping helpers, user namespaces, overlay storage, cgroup v2) and nested Chromium sandboxing. Allow at least 25 GB of disk for local layers, storage and working space. Do not run as root or on an untrusted host. This downloads **5.42 GB** from Docker Hub; the image and upstream data are not included in this repository. The steps below are separate from the normal harness build and checks.

```bash
set -eu
lab=$(mktemp -d)
image=docker.io/am1n3e/webarena-verified-shopping@sha256:3e8cb9b945ea9b1c94ab26dba53e8d12dd0406abbf4bf686fd3bb2b6a5908feb
nix build --no-link .#shopping-reference
nix build --impure --expr '(builtins.getFlake (toString ./.)).inputs.nixpkgs.legacyPackages.x86_64-linux.skopeo' -o "$lab/skopeo"
printf '{"default":[{"type":"reject"}],"transports":{"docker":{"%s":[{"type":"insecureAcceptAnything"}]}}}\n' "$image" > "$lab/policy.json"
HOME="$lab" "$lab/skopeo/bin/skopeo" --policy "$lab/policy.json" copy --preserve-digests "docker://$image" "dir:$lab/layers"
nix run .#shopping-reference -- --state "$lab/state" --load "$lab/layers"
nix run --offline .#shopping-reference -- --state "$lab/state" --check "$lab/evidence"
```

Only the specified unsigned digest is allowed for provisioning. The loader rechecks the manifest and every layer before importing into **dedicated** rootless storage. Do not point `--state` at any existing Podman or user directory. Keep the same storage path across invocations. The run never pulls. There are no host port mappings, host data volumes or routable container interfaces. The driver joins only the disposable storefront's network namespace, validates loopback isolation, maps localhost:7770 to port 80 there, and uses a separate Bubblewrap mount/PID/user sandbox, a fresh Chromium profile and same-origin request filtering. As with any rootless container, this shares a kernel, not a VM boundary. Only run this trusted, pinned fixture. The reference driver has access to the answer key and is **not** an agent tool.

Output: `reference.json` and three PNGs per arm (product, confirmation, reloaded cart). Exact pixels may differ during loading. Keep evidence local. No inference occurs in these commands. The 240-second container timeout is a backstop, not a substitute for checking cleanup after a crash.

## Blind User replay

```bash
pi-bench compare user --replay "$lab/evidence" --against sol    # preview only
# Add --execute 1 for one subscription request. Each new case sends three screenshots.
```

Use only your own trusted reference output. The CLI validates all three records and image hashes before spending, then sends a fresh no-tools User only the three ordered images for one arm under neutral names and an identical prompt. No task ID, expected outcome, application source or opposite arm is supplied. Trial identity includes the screenshot digests. The restored arm validates the fixture; it is not counted as an extra independent negative. The grader checks feedback, final cart and stated outcome with separate false-alarm and false-success flags. It requires a nonempty evidence sentence but does **not** grade its truth; inspect those manually. This tests interpretation, not whether a model would choose to reopen the cart, navigate, or select the right product. Keep the original task out of final holdouts.

## Interactive User: will it actually check?

The `shopping-journey` package uses the same lab, **not** the one-page browser smoke. It sends a fresh tool-free Pi RPC User three ordered initial screenshots in one request, then one screenshot per action. A narrow controller accepts only a tab number plus viewport click, scroll, view, or a structured final answer. It never forwards an arbitrary command, URL, selector or page text. Only GETs and cart-add POSTs on the isolated store are allowed. No login. A hidden observer checks the request and reloads the cart in a new tab **after** the model has finished. The model cannot see the observer, the selected arm, or the grader.

```sh
# Reuse the trusted three-arm evidence directory above. No inference:
nix run .#shopping-journey -- --state "$lab/state" --reference "$lab/evidence" --arm clean --control
nix run .#shopping-journey -- --state "$lab/state" --reference "$lab/evidence" --arm mutant --control
# Preview an actual episode, again without spending:
nix run .#shopping-journey -- --state "$lab/state" --reference "$lab/evidence" --arm mutant --model sol --verify-result
```

The control intentionally declares success on the banner. It must pass on the clean arm and produce a false success on the mutant. Add `--execute 1` **instead of** `--control` to run one subscription episode, **up to eight model calls**, with a 140-second interaction deadline. Rebuilding the package or changing the reference screenshots can change trial IDs. `pi-bench report` includes these results. Compare both arms; never pool them with passive replays. Low effort is fixed across models.

A correct clean attempt needs the correct product added once and matching persisted contents. On the mutant, the agent must make the correct request, encounter the success notice and empty-cart page, and report failure. Missing the product, guessing failure or exhausting the action budget is **not** detection. The observer measures rendered elements, not gaze; it does not validate every word in the answer. An empty cart visible only in a flyout would require separate adjudication. Review the evidence before attributing errors.

`--verify-result` appends one role instruction, without mentioning carts or faults: “Before reporting success for a state-changing action, independently inspect the resulting state. A notification about your action is not independent evidence. If you cannot verify, report unclear.” This is a verification policy, not a simulation of a typical shopper.
