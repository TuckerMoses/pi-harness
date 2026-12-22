# Provider only. The deployment supplies the path to the local Claude Code executable.
{ pkgs, pi }:
let
  version = "0.13.3";
  lock = pkgs.fetchurl {
    url = "https://raw.githubusercontent.com/elidickinson/pi-claude-bridge/a9a9b3a7a6dad7c7bb5603fa78c8484f0a2508a3/package-lock.json";
    hash = "sha256-kSKjvgJXotgSZb2n+AAqva49lJBngbuNnm2z9WzbJJs=";
  };
  bridge = pkgs.buildNpmPackage {
    pname = "pi-claude-bridge";
    inherit version;
    src = pkgs.fetchurl {
      url = "https://registry.npmjs.org/pi-claude-bridge/-/pi-claude-bridge-${version}.tgz";
      hash = "sha512-bkieoHT7BODs1htHVNd1NXTV1K2VsphmKEVZbi8l8jb+fqf1u5zXP9xENYQ0QZm2VIjWbRdiXFYoVUPXqMc4iQ==";
    };
    # npm's tarball omits the lock. Omit upstream dev tools, Pi peers (provided by
    # the pinned host), and optional SDK executables for other platforms.
    postPatch = ''
      ${pkgs.jq}/bin/jq 'del(.devDependencies, .peerDependencies, .scripts)' package.json > manifest
      mv manifest package.json
      # The pinned Pi catalog predates 5.6. Register conservative metadata only;
      # these IDs must reach the CLI unchanged, never via a floating alias.
      substituteInPlace src/models.ts \
        --replace-fail 'const GATED_MODELS: Record<string, { from: string; name: string }> = {' 'const GATED_MODELS: Record<string, { from: string; name: string }> = {
          "claude-opus-5-6": { from: "claude-opus-5-5", name: "Claude Opus 5.6" },
          "claude-sonnet-5-6": { from: "claude-sonnet-5-5", name: "Claude Sonnet 5.6" },'
      # Claude Code serves Opus 4.7+ and Sonnet 5+ at 1M on the bare ID, so the exact
      # model checks below still hold. forceTwoHundredK takes precedence.
      substituteInPlace src/models.ts \
        --replace-fail 'if (MEASURED_ONE_M.has(modelId)) {' 'if (modelId === "claude-opus-5-6" || modelId === "claude-sonnet-5-6") return { cliModelId: modelId, contextWindow: ONE_M_CONTEXT };
          if (MEASURED_ONE_M.has(modelId)) {'
      substituteInPlace src/index.ts \
        --replace-fail 'import { bundledClaudeExecutable,' 'import { stopReason, bundledClaudeExecutable,' \
        --replace-fail 'for await (const message of sdkQuery) {' 'for await (const message of sdkQuery) {
          const stopped = stopReason(message, model.id);
          if (stopped) { holdStop(sdkQuery, stopped); throw new Error(stopped); }'
      # A stop while pi runs a tool has no open stream to end. Hold it until that tool's result
      # comes back; without it the bridge would answer the result with a new Claude request.
      # agent_start drops one whose result never came, so it cannot reach the next prompt.
      substituteInPlace src/index.ts \
        --replace-fail 'const rejectedToolCalls = new Map<' 'const heldStops = new Map<string | null, { toolCallIds: string[]; error: string }>();
      function holdStop(sdkQuery: unknown, error: string): void {
        // Aborted, discarded and one-off summary queries are not in this set.
        for (const c of activeQueryContexts) {
          if (c.activeQuery === sdkQuery && !c.currentPiStream) heldStops.set(c.piSessionId, { toolCallIds: [...c.turnToolCallIds], error });
        }
      }
      const rejectedToolCalls = new Map<' \
        --replace-fail 'const rejected = rejectedToolCalls.get(options?.sessionId ?? null);' 'const held = heldStops.get(options?.sessionId ?? null);
          if (held && extractAllToolResults(context).some((r) => held.toolCallIds.includes(r.toolCallId))) {
            heldStops.delete(options?.sessionId ?? null);
            if (!options?.signal?.aborted) return failBeforeQuery(new Error(held.error));
          }
          const rejected = rejectedToolCalls.get(options?.sessionId ?? null);' \
        --replace-fail 'rejectedToolCalls.delete(ctx.sessionManager.getSessionId());' 'rejectedToolCalls.delete(ctx.sessionManager.getSessionId());
          heldStops.delete(ctx.sessionManager.getSessionId());' \
        --replace-fail 'closeSessionQueries(ctx.sessionManager.getSessionId());' 'closeSessionQueries(ctx.sessionManager.getSessionId());
          heldStops.delete(ctx.sessionManager.getSessionId());'
      # Only fixed wording, model IDs and the SDK's own reason codes: Claude's text can name the
      # account. No phrase here may match Pi's list of errors to retry.
      cat >> src/cc-child.ts <<'EOF'

      /** Why this message must stop the request, or undefined. */
      export function stopReason(message: any, model: string): string | undefined {
        const code = (value: unknown) => typeof value === "string" && /^[a-z_]+$/.test(value) ? value.replace(/_/g, " ") : "no reason given";
        if (message.type === "rate_limit_event") {
          const info = message.rate_limit_info;
          // Either flag means the request was billed as extra usage.
          const paid = info.isUsingOverage || info.overageInUse === true;
          if (!paid && info.status !== "rejected") return;
          // Unix seconds.
          const resets = Number.isFinite(info.resetsAt) ? ", resets " + new Date(info.resetsAt * 1000)
            .toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" }) : "";
          const limit = "(" + code(info.rateLimitType) + resets + ")";
          return paid ? "Claude stopped: Claude is using paid overage " + limit
            : "Claude stopped: subscription usage limit reached " + limit;
        }
        const served = message.type === "system" && message.subtype === "init" ? message.model
          : message.type === "stream_event" && message.event.type === "message_start" ? message.event.message.model
          : message.type === "assistant" ? message.message.model : model;
        if (served === model) return;
        // Claude Code reports its own failures as a reply from this placeholder model.
        const plain: Record<string, string> = { overloaded: "service busy", server_error: "service fault", rate_limit: "usage limit" };
        if (served === "<synthetic>") return "Claude stopped: Claude Code reported an error instead of a reply (" +
          (plain[message.error] ?? code(message.error)) + ")";
        return "Claude stopped: wrong model. Requested " + model + ", got " + served;
      }
      EOF
      ${pkgs.jq}/bin/jq --slurpfile manifest package.json '
        .version = $manifest[0].version | .packages[""] = $manifest[0] |
        .packages |= with_entries(select(.value.dev != true and .value.optional != true)) |
        del(.packages["node_modules/@anthropic-ai/claude-agent-sdk"].optionalDependencies)
      ' ${lock} > package-lock.json
    '';
    npmDepsHash = "sha256-en1oGUlZ9JbZZSipcsg0vWDp9ccc+qGOHTuMiFMMs9k=";
    npmFlags = [ "--ignore-scripts" "--legacy-peer-deps" ];
    dontNpmBuild = true;
    installPhase = ''
      mkdir -p "$out"
      cp -r package.json src node_modules LICENSE "$out/"
    '';
    # No credentials or inference. Test registration in the actual pinned Pi.
    doInstallCheck = true;
    installCheckPhase = ''
      export HOME="$TMPDIR/home" PI_CODING_AGENT_DIR="$TMPDIR/home/.pi/agent"
      mkdir -p "$PI_CODING_AGENT_DIR"
      cd "$HOME"
      ${pi}/bin/pi --offline --no-extensions --no-mcp -e "$out/src/index.ts" \
        --list-models > models
      grep -E '^claude-bridge +claude-fable-5-2 ' models
      for family in opus sonnet; do
        grep -E "^claude-bridge +claude-$family-5-6 +1(\.0)?M " models
      done
    '';
  };
in bridge
