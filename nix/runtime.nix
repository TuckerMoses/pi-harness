{ pkgs, pi, extensions, bridge, team, project, herdrSource, preview ? null, frontendDesign ? null }:
let
  inherit (pkgs) lib;
  tasks = import ./tasks.nix { inherit pkgs; };
  tools = with pkgs; [ bash coreutils findutils gnugrep gawk gnused jq python313 ];
  # A task gets only its tool closure. Never mount /nix/store wholesale: it
  # also contains the verifier, oracle, private machine configs and source.
  closure = roots: "${pkgs.closureInfo { rootPaths = roots; }}/store-paths";
  pytest = pkgs.python313.withPackages (p: [ p.pytest ]);
  cfg = pkgs.writeText "pi-harness-runtime.json" (builtins.toJSON {
    inherit tasks team project frontendDesign;
    preview = if preview == null then null else {
      user = "${preview.user}/bin/browser-preview-user";
      frontend = "${preview.frontend}/bin/browser-preview-frontend";
      client = pkgs.writeShellScript "pih-viewport" ''
        export PI_MCP=${pi}/lib/node_modules/pi-monorepo/node_modules/@earendil-works/pi-mcp/dist/index.js
        exec ${lib.getExe pkgs.nodejs_24} ${../pih/viewport.mjs} "$@"
      '';
    };
    herdr = pkgs.runCommand "pi-herdr-state.ts" {} ''
      cp ${herdrSource}/src/integration/assets/pi/herdr-agent-state.ts "$out"
    '';
    qualification = ../benchmarks/qualification.json;
    manager = import ./manager.nix { inherit pkgs; };
    git = "${pkgs.gitMinimal}/bin";
    pi = "${pi}/bin/pi";
    shell = "${pkgs.bash}/bin/bash";
    bwrap = "${pkgs.bubblewrap}/bin/bwrap";
    tools = lib.makeBinPath tools;
    guidanceBin = "${extensions.guidance}/bin";
    paths = closure tools;
    verifierPython = "${pytest}/bin/python3";
    verifierPaths = closure (tools ++ [ pytest pkgs.gitMinimal ]);
    evidenceServer = "${pkgs.mcp-server-filesystem}/bin/mcp-server-filesystem";
    evidencePaths = closure [ pkgs.mcp-server-filesystem ];
    extensions = {
      permissions = "${extensions.permissions}/src/index.ts";
      guidance = "${extensions.guidance}/skills/modern-web-guidance/SKILL.md";
      lsp = "${extensions.lsp}/extensions/pi-lsp/index.ts";
      nicobailon = "${extensions.nicobailon}/bundle/index.js";
      tintinweb = "${extensions.tintinweb}/src/index.ts";
      ponytail = "${extensions.ponytail}/skills/ponytail/SKILL.md";
      bridge = "${bridge}/src/index.ts";
    };
  });
  app = pkgs.runCommand "pi-harness-src" {} ''
    mkdir "$out"
    cp -r ${../pih} "$out/pih"
  '';
in pkgs.writeShellApplication {
  name = "pih";
  passthru.runtime = cfg;
  text = ''
    export PIH_RUNTIME=${cfg}
    exec ${pkgs.python3}/bin/python3 -I -B ${app}/pih/main.py "$@"
  '';
}
