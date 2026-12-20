# Document-only SWE-Lancer Manager calibration. The full upstream image and
# repository are NOT available to the agent. Keep scorer input off its prompt.
{ pkgs }:
let
  revision = "b78dab1da774a6456b1ed9c48c9ff194ee3ff36d";
  source = pkgs.fetchurl {
    url = "https://raw.githubusercontent.com/openai/preparedness/${revision}/project/swelancer/all_swelancer_tasks.csv";
    hash = "sha256-XDptRXC0m+DZ/O2Y9bMkh0ILFvJcmNZliDDjH6A/BJo=";
  };
  cases = [ "24366-manager-0" "24393-manager-0" "42939-manager-0" ];
  subset = pkgs.runCommand "manager-calibration" { } ''
    mkdir "$out"
    ${pkgs.python3}/bin/python3 ${../benchmarks/manager.py} ${source} "$out" ${pkgs.lib.escapeShellArgs cases}
  '';
in pkgs.lib.genAttrs cases (name: {
  inherit revision;
  role = "orchestrator";
  document = "${subset}/${name}.json";
  answer = "${subset}/${name}.answer";
})
