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
        --replace-fail 'for await (const message of sdkQuery) {' 'for await (const message of sdkQuery) {
          if ((message.type === "system" && message.subtype === "init" && message.model !== model.id) ||
              (message.type === "stream_event" && message.event.type === "message_start" && message.event.message.model !== model.id) ||
              (message.type === "assistant" && message.message.model !== model.id) ||
              (message.type === "rate_limit_event" && (message.rate_limit_info.isUsingOverage || message.rate_limit_info.status === "rejected")))
            throw new Error("Claude subscription or exact model mismatch");'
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
