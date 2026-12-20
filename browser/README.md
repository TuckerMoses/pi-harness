# Isolated browser pilot

Two opt-in **stdio MCP servers**, not model or login profiles. Each opens the same invented page on the first valid call. No arbitrary URL, preview, project directory, browser profile or other argument is accepted. They are not enabled by the default launcher.

| Flake package | Exact server tools | Observations |
|---|---|---|
| `browser-user` | `screenshot()`, `click_xy(x, y)` | Only one 800×480 PNG per successful action. Integer viewport coordinates, x = 0–799, y = 0–479. No element names, references, page text or generated code. |
| `browser-frontend` | Both User tools plus `snapshot()`, `click_ref(ref)` | Inspect the accessibility tree, then click a reference from the latest snapshot. Any click invalidates the references. No arbitrary selectors. |

`server.mjs` implements these tools rather than forwarding the upstream server's tools. It checks arguments, rejects extra fields and concurrent actions, reconstructs image results, and keeps errors generic. Neither profile exposes evaluation, keyboard input, raw network calls, file access, downloads, resources or direct Playwright configuration. The fixed page runs its own click handler. The User restriction concerns what the caller can supply and observe, not how a browser renders a page.

The default backend is the pinned Playwright MCP server, reached over stdio through Pi's bundled `@earendil-works/pi-mcp` client. The outer server uses the TypeScript MCP SDK bundled with the existing pinned evidence dependency; it does **not** launch a filesystem server. Pi pins and both package layouts matter when upgrading.

**Why use the public API instead of the CLI?** Playwright MCP 0.0.69 with Playwright 1.59.1 injects a TCP debugging port even for isolated Chromium launches (`tools/mcp/browserFactory.js`). The launcher rejects that. The CLI's `--sandbox` also leaves the Linux Chromium channel default in effect. `playwright-server.mjs` calls the package's unmodified `createConnection(config, contextGetter)` API instead. Playwright launches guarded Chromium with `chromiumSandbox: true` over pipes, then supplies a new non-persistent context with downloads and service workers disabled. Only explicit Frontend snapshots are requested; automatic snapshots and code generation are off.

## Qualification without inference

From the repository root, with the locked inputs and dependencies already available locally:

```sh
nix run --offline --no-write-lock-file .#browser-smoke > lantern.png
# Separate diagnostic, not a fallback or evidence of Playwright compatibility:
nix run --offline --no-write-lock-file .#browser-control > control.png
```

Use fresh output files and check exit status. Obtaining missing Nix inputs is separate: `--offline` disables substitution but does not confine fixed-output builders. When provisioning is permitted, `nix build --no-link .#browser-smoke .#browser-user .#browser-frontend` prepares the Playwright packages. Building does not run a browser.

Each check runs the two profiles in separate namespaces. Inside each, a temporary `mcp.json` is inspected by the real `pi mcp list --json`. The check requires exactly one connected server, hidden by default, with just the listed tools direct and no resources. Pi's MCP client then tests discovery, schemas, blocked tools, malformed calls, inline PNG content and a stable changed frame. User misses the button first, then clicks (240, 242) using only coordinates. Frontend finds **Light lantern** in the accessibility tree, clicks its reference, rejects the stale reference, and checks for **Lantern lit**. The final Frontend image goes to stdout. No model, fake inference endpoint or agent session is needed. This tests Pi MCP discovery and content conversion, not what a provider or model would do.

`browser-control` uses the same checks and server code but drives Chromium's DevTools pipe directly. The User control does not query the DOM or accessibility tree. The check does not silently switch backends when Playwright fails. Both commands above use the locked Chromium; neither is part of `nix flake check`. Compare the two final images to distinguish a rendering difference from a protocol failure; byte equality is not guaranteed across upgrades.

## Integration boundary

For a future isolated client, use exactly one built executable as the stdio command, **not** raw `playwright-mcp`. The `fixture` server name yields `mcp__fixture__screenshot` and `mcp__fixture__click_xy` for User. Frontend adds `mcp__fixture__snapshot` and `mcp__fixture__click_ref`. Use a fresh agent directory with no other servers, `autoEnableCodemode: false`, `exposure: "hidden"` and exact `toolExposure` overrides as in `smoke.mjs`. A live Pi integration must separately exclude all other tools, extensions and ambient context. Adding this server to an ordinary editing session does **not** make that session a restricted User.

Requires unprivileged user namespaces, including nesting for Chromium's own sandbox. Bubblewrap isolates the server, browser and one-page HTTP fixture together. Only the selected Nix closure, fixture, scripts and font config are mounted read-only; home, profile and artifacts are disposable. There is no shared desktop, debug port, writable host mount or ambient browser configuration. Each launch has a 40-second deadline, including time awaiting input.

Before binding `127.0.0.1` on an OS-assigned port, the server checks that the network namespace changed and only loopback is visible. Origin filtering is secondary. The launcher requires a temporary profile and pipe transport and rejects sandbox-disabling arguments. Before interaction and after clicks the server checks renderer PID nesting, seccomp, no-new-privileges and that the fixture is the sole TCP listener across IPv4 and IPv6. Stop on a failed check. This is a trusted fixed fixture, not an isolation claim for arbitrary websites or a frontend benchmark.
