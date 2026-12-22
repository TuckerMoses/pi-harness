# No activation scripts, credential copies or replacement of Pi's writable settings.
{ runtime, preview }:
{ lib, config, ... }:
let
  cfg = config.programs.pi-harness;
  inherit (runtime) pkgs extensions;
  # Materialize only selected documents, not a read grant to their source tree.
  document = file: pkgs.runCommand "pi-reference.md" {} ''
    cp ${lib.escapeShellArg "${file}"} "$out"
  '';
  references = lib.mapAttrs (_: document) cfg.team.references;
  frontendDesign = if cfg.project.frontendDesign == null then null else document cfg.project.frontendDesign;
  panes = cfg.native.backend == "herdr";
  inherit (cfg.native) capture recovery todo autoMode expandedRoles;
  project = import ./policy.nix { inherit pkgs extensions references frontendDesign panes capture recovery todo autoMode expandedRoles; };
  inherit (cfg.native) modelPreset reviewClaude;
  claudeEnabled = cfg.native.fable || modelPreset == "claude" || cfg.native.claude;
  bench = import ./runtime.nix (runtime // { inherit project frontendDesign panes modelPreset claudeEnabled; }
    // lib.optionalAttrs cfg.browser.enable { inherit preview; });
  native = import ./native.nix {
    inherit pkgs extensions panes capture recovery todo autoMode expandedRoles;
    inherit (cfg.native) router;
    runtime = bench.nativeRuntime;
    bridge = if claudeEnabled then runtime.bridge else null;
    inherit reviewClaude;
    bench = if cfg.bench.enable || cfg.browser.enable || modelPreset == "claude" then bench else null;
  };
  autocompact = import ./autocompact.nix { inherit pkgs; };
  referenceList = lib.optionalString (references != {}) (''

      Read these documents with the read tool when called for by the instructions above:
    '' + lib.concatStringsSep "\n" (lib.mapAttrsToList (key: file: "- ${key}: ${file}") references));
in {
  options.programs.pi-harness = {
    enable = lib.mkEnableOption "Pi harness configuration";
    bench.enable = lib.mkEnableOption "the standalone pi-bench evaluation and reporting tool";
    usagePolicy = lib.mkOption {
      type = lib.types.nullOr (lib.types.submodule {
        options = lib.genAttrs [ "notify" "review" "pause" "ceiling" ]
          (_: lib.mkOption { type = lib.types.ints.between 1 100; });
      });
      default = null;
      description = "Advisory Claude usage thresholds in percent. Does not enable inference.";
    };
    native.enable = lib.mkEnableOption "managed roles and automatic routing in ordinary Pi (requires reviewed settings)";
    native.fable = lib.mkEnableOption "legacy spelling of native.claude";
    native.claude = lib.mkEnableOption "selectable guarded Claude models (Max/Ultra with extra usage disabled)";
    native.modelPreset = lib.mkOption {
      type = lib.types.enum [ "openai" "claude" ];
      default = "openai";
      description = "Base role defaults. The mixed Claude preset includes /role benchmark and requires Herdr.";
    };
    native.reviewClaude = lib.mkEnableOption "send Claude actions, instructions and selected history to OpenAI Luna for approval review";
    native.capture = lib.mkEnableOption "bounded previews and branch-local paging for oversized native results in direct shell roles";
    native.recovery = lib.mkEnableOption "branch-local reminders and recall after ordinary Pi compaction";
    native.todo = lib.mkEnableOption "a visible task list that survives compaction and reload";
    native.autoMode = lib.mkEnableOption "pi-automode review of shell and delegation asks via OpenAI subscription Luna";
    native.expandedRoles = lib.mkEnableOption "writable General and reviewed shell checks for specialists and Herdr workers (requires autoMode)";
    native.router = lib.mkOption {
      type = lib.types.enum [ "local" "gemini" "openai" ];
      default = "local";
      description = "Local rules or external Decisions on each unresolved user turn, including recent intent, with a separate private key.";
    };
    native.backend = lib.mkOption {
      type = lib.types.enum [ "portable" "herdr" ];
      default = "portable";
      description = "Select exactly one delegation host. Herdr is an experimental, operator-specific option.";
    };
    btw.enable = lib.mkEnableOption "load pi-btw for contextual tool-free side threads on OpenAI subscription models";
    lowVerbosity = lib.mkEnableOption "concise replies without reducing reasoning effort";
    foldReads = lib.mkEnableOption "fold consecutive successful text inspections in the Pi TUI";
    tidy = lib.mkEnableOption "group calls and fold completed turns with pi-tidy instead of foldReads";
    betterRender = lib.mkEnableOption "render assistant Markdown with text-only pi-better-render in the Pi TUI";
    browser.enable = lib.mkEnableOption "pi-bench with isolated public static demo review in Chromium (x86_64 Linux)";
    team.references = lib.mkOption {
      type = lib.types.attrsOf lib.types.path;
      default = {};
      description = "Non-secret reference documents named in shared instructions. Only these files receive read grants.";
    };
    project.frontendDesign = lib.mkOption {
      type = lib.types.nullOr lib.types.path;
      default = null;
      description = "Optional, non-secret design guide for project Frontend prompts only.";
    };
  };
  config = lib.mkIf cfg.enable {
    home.packages = lib.optional (cfg.bench.enable || cfg.browser.enable) bench;
    xdg.configFile."pi-harness/usage.json" = lib.mkIf (cfg.usagePolicy != null) {
      text = builtins.toJSON cfg.usagePolicy;
    };
    assertions = [{
      assertion = cfg.usagePolicy == null || (with cfg.usagePolicy;
        notify < review && review < pause && pause < ceiling);
      message = "Pi usage thresholds require notify < review < pause < ceiling.";
    } {
      assertion = !(capture || recovery || todo || autoMode || claudeEnabled || cfg.native.router != "local") || cfg.native.enable;
      message = "Capture, recovery, todo, auto mode, Fable and Decisions require native roles.";
    } {
      assertion = modelPreset != "claude" || panes;
      message = "The Claude preset needs Herdr for managed Claude workers.";
    } {
      assertion = !reviewClaude || (autoMode && claudeEnabled);
      message = "Claude review requires autoMode and the Claude bridge.";
    } {
      assertion = !expandedRoles || autoMode;
      message = "Expanded roles require native.autoMode for shell review.";
    } {
      assertion = !(cfg.tidy && cfg.foldReads);
      message = "Use either tidy or foldReads, not both.";
    } {
      assertion = !panes || cfg.native.enable;
      message = "Herdr requires native roles.";
    }];
    home.file = lib.optionalAttrs cfg.btw.enable {
        ".pi/agent/extensions/pi-btw".source = extensions.pi-btw;
      }
      // lib.optionalAttrs cfg.tidy {
        ".pi/agent/extensions/pi-tidy".source = extensions.pi-tidy;
      }
      // lib.optionalAttrs cfg.betterRender {
        ".pi/agent/extensions/pi-better-render".source = extensions.pi-better-render;
      }
      // lib.optionalAttrs cfg.foldReads {
        ".pi/agent/extensions/fold-reads.ts".source = ../extensions/fold-reads.ts;
      }
      // lib.optionalAttrs cfg.lowVerbosity {
        ".pi/agent/extensions/low-verbosity.ts".source = ../extensions/low-verbosity.ts;
      }
      // lib.optionalAttrs (cfg.native.enable && references != {}) {
        ".pi/agent/AGENTS.md".text = lib.mkAfter referenceList;
      }
      // lib.optionalAttrs panes {
        ".pi/agent/herdr-agents/config.json".text = builtins.toJSON {
          herdr.backend = "auto"; # Herdr Core in the app's terminals, else the classic CLI.
          spawning.maxDepth = 1;
          persistent.maxAgents = 2;
        };
      }
      // lib.optionalAttrs cfg.native.enable {
        ".pi/agent/extensions/pi-harness".source = native;
        ".pi/agent/extensions/autocompact.ts".source = autocompact;
        ".pi/agent/agents".source = "${project}/agents";
        ".pi/agent/extensions/subagent/config.json".source = "${project}/extensions/subagent/config.json";
        ".pi/agent/extensions/pi-permission-system/config.json".source = "${project}/extensions/pi-permission-system/config.json";
      };
  };
}
