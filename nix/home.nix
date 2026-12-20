# No activation scripts, credential copies, or changes to stock Pi.
{ pih, team }:
{ lib, config, ... }:
let
  cfg = config.programs.pi-harness;
  dir = ".local/share/pi-harness/team";
in {
  options.programs.pi-harness = {
    enable = lib.mkEnableOption "the pih role launcher alongside Pi";
    team.enable = lib.mkEnableOption "an independent, read-only planning profile";
    team.instructions = lib.mkOption {
      type = lib.types.lines;
      default = "";
      description = "Shared operator instructions; use the same non-secret source as Pi's AGENTS.md.";
    };
  };
  config = lib.mkIf cfg.enable {
    home.packages = [ pih ];
    assertions = [{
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
