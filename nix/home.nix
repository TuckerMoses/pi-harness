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
  team = import ./team.nix { inherit pkgs extensions references; };
  panes = cfg.native.backend == "herdr";
  inherit (cfg.native) capture recovery;
  project = import ./team.nix { inherit pkgs extensions references frontendDesign panes capture recovery; project = true; };
  pih = import ./runtime.nix (runtime // { inherit team project frontendDesign; }
    // lib.optionalAttrs cfg.browser.enable { inherit preview; });
  native = import ./native.nix {
    inherit pkgs extensions panes capture recovery;
    runtime = pih.runtime;
    bridge = if cfg.native.fable then runtime.bridge else null;
  };
  referenceList = lib.optionalString (references != {}) (''

      Read these documents with the read tool when called for by the instructions above:
    '' + lib.concatStringsSep "\n" (lib.mapAttrsToList (key: file: "- ${key}: ${file}") references));
  managed = name: source: let dir = ".local/share/pi-harness/${name}"; in {
    "${dir}/AGENTS.md".text = cfg.team.instructions + referenceList;
    "${dir}/settings.json".source = "${source}/settings.json";
    "${dir}/agents".source = "${source}/agents";
    "${dir}/extensions".source = "${source}/extensions";
  };
in {
  options.programs.pi-harness = {
    enable = lib.mkEnableOption "the pih role launcher alongside Pi";
    usagePolicy = lib.mkOption {
      type = lib.types.nullOr (lib.types.submodule {
        options = lib.genAttrs [ "notify" "review" "pause" "ceiling" ]
          (_: lib.mkOption { type = lib.types.ints.between 1 100; });
      });
      default = null;
      description = "Advisory Claude usage thresholds in percent. Does not enable inference.";
    };
    native.enable = lib.mkEnableOption "managed roles and automatic routing in ordinary Pi (requires reviewed settings)";
    native.fable = lib.mkEnableOption "explicit Fable selection in direct sessions (requires Claude Max/Ultra with extra usage disabled)";
    native.capture = lib.mkEnableOption "bounded previews and branch-local paging for oversized native results in direct shell roles";
    native.recovery = lib.mkEnableOption "branch-local reminders and recall after ordinary Pi compaction";
    native.backend = lib.mkOption {
      type = lib.types.enum [ "portable" "herdr" ];
      default = "portable";
      description = "Select exactly one delegation host. Herdr is an experimental, operator-specific option.";
    };
    btw.enable = lib.mkEnableOption "auto-load /btw for isolated side questions on supported OpenAI subscription models";
    lowVerbosity = lib.mkEnableOption "concise replies without reducing reasoning effort";
    team.enable = lib.mkEnableOption "an independent, read-only planning profile";
    project.enable = lib.mkEnableOption "a separate trusted working profile with supervised writer delegation";
    browser.enable = lib.mkEnableOption "isolated public static demo review with Chromium (x86_64 Linux)";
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
    team.instructions = lib.mkOption {
      type = lib.types.lines;
      default = "";
      description = "Shared operator instructions; use the same non-secret source as Pi's AGENTS.md.";
    };
  };
  config = lib.mkIf cfg.enable {
    home.packages = [ pih ];
    xdg.configFile."pi-harness/usage.json" = lib.mkIf (cfg.usagePolicy != null) {
      text = builtins.toJSON cfg.usagePolicy;
    };
    assertions = [{
      assertion = cfg.usagePolicy == null || (with cfg.usagePolicy;
        notify < review && review < pause && pause < ceiling);
      message = "Pi usage thresholds require notify < review < pause < ceiling.";
    } {
      assertion = !(cfg.team.enable || cfg.project.enable) || cfg.team.instructions != "";
      message = "Managed profiles require explicit shared instructions via team.instructions.";
    } {
      assertion = !(capture || recovery || cfg.native.fable) || cfg.native.enable;
      message = "Capture, recovery and Fable require native roles.";
    } {
      assertion = !panes || (cfg.native.enable && !cfg.project.enable);
      message = "Herdr requires native roles without the legacy project profile.";
    }];
    home.file = (lib.optionalAttrs cfg.team.enable (managed "team" team))
      // (lib.optionalAttrs cfg.project.enable (managed "project" project))
      // lib.optionalAttrs cfg.btw.enable {
        ".pi/agent/extensions/btw.ts".source = "${extensions.btw-pi}/extensions/btw.ts";
      }
      // lib.optionalAttrs cfg.lowVerbosity {
        ".pi/agent/extensions/low-verbosity.ts".source = ../extensions/low-verbosity.ts;
      }
      // lib.optionalAttrs (cfg.native.enable && references != {}) {
        ".pi/agent/AGENTS.md".text = lib.mkAfter referenceList;
      }
      // lib.optionalAttrs panes {
        ".pi/agent/herdr-agents/config.json".text = builtins.toJSON {
          herdr.backend = "legacy";
          spawning.maxDepth = 1;
          persistent.maxAgents = 2;
        };
      }
      // lib.optionalAttrs cfg.native.enable {
        ".pi/agent/extensions/pi-harness".source = native;
        ".pi/agent/agents".source = "${project}/agents";
        ".pi/agent/extensions/subagent/config.json".source = "${project}/extensions/subagent/config.json";
        ".pi/agent/extensions/pi-permission-system/config.json".source = "${project}/extensions/pi-permission-system/config.json";
      };
  };
}
