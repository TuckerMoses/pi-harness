# No activation scripts, credential copies, or changes to stock Pi.
{ pih, team }:
{ lib, config, ... }:
let
  cfg = config.programs.pi-harness;
  dir = ".local/share/pi-harness/team";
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
      assertion = !cfg.team.enable || cfg.team.instructions != "";
      message = "The team profile requires explicit shared instructions.";
    }];
    home.file = lib.mkIf cfg.team.enable {
      "${dir}/AGENTS.md".text = cfg.team.instructions;
      "${dir}/settings.json".source = "${team}/settings.json";
      "${dir}/agents".source = "${team}/agents";
      "${dir}/extensions".source = "${team}/extensions";
    };
  };
}
