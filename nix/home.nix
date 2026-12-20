# No activation scripts, credential copies, or changes to stock Pi.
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
  project = import ./team.nix { inherit pkgs extensions references frontendDesign; project = true; };
  pih = import ./runtime.nix (runtime // { inherit team project frontendDesign; }
    // lib.optionalAttrs cfg.browser.enable { inherit preview; });
  managed = name: source: let dir = ".local/share/pi-harness/${name}"; in {
    "${dir}/AGENTS.md".text = cfg.team.instructions + lib.optionalString (references != {}) (''

      Read these documents with the read tool when called for by the instructions above:
    '' + lib.concatStringsSep "\n" (lib.mapAttrsToList (key: file: "- ${key}: ${file}") references));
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
    }];
    home.file = (lib.optionalAttrs cfg.team.enable (managed "team" team))
      // (lib.optionalAttrs cfg.project.enable (managed "project" project));
  };
}
