# pi-harness is optional. No activation script, credentials, or changes to stock Pi.
{ pih }:
{ lib, config, ... }:
{
  options.programs.pi-harness.enable = lib.mkEnableOption "the pih role launcher alongside Pi";
  config = lib.mkIf config.programs.pi-harness.enable {
    home.packages = [ pih ];
  };
}
