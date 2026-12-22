{ pkgs, pi, extensions, bridge, project, herdrSource, panes ? false, modelPreset ? "openai", claudeEnabled ? false, preview ? null, frontendDesign ? null }:
let
  inherit (pkgs) lib;
  tasks = import ./tasks.nix { inherit pkgs; };
  tools = with pkgs; [ bash coreutils findutils gnugrep gawk gnused jq python313 ];
  # A task gets only its tool closure. Never mount /nix/store wholesale: it
  # also contains the verifier, oracle, private machine configs and source.
  closure = roots: "${pkgs.closureInfo { rootPaths = roots; }}/store-paths";
  pytest = pkgs.python313.withPackages (p: [ p.pytest ]);
  policy = {
    inherit project frontendDesign modelPreset claudeEnabled panes;
    pi = "${pi}/bin/pi";
    tools = lib.makeBinPath tools;
    extensions.guidance = "${extensions.guidance}/skills/modern-web-guidance/SKILL.md";
  };
  cfg = pkgs.writeText "pi-bench-runtime.json" (builtins.toJSON (policy // {
    inherit tasks;
    preview = if preview == null then null else {
      user = "${preview.user}/bin/browser-preview-user";
      frontend = "${preview.frontend}/bin/browser-preview-frontend";
      client = pkgs.writeShellScript "pi-bench-viewport" ''
        export PI_MCP=${pi}/lib/node_modules/pi-monorepo/node_modules/@earendil-works/pi-mcp/dist/index.js
        exec ${lib.getExe pkgs.nodejs_24} ${../lib/viewport.mjs} "$@"
      '';
    };
    qualification = ../benchmarks/qualification.json;
    manager = import ./manager.nix { inherit pkgs; };
    git = "${pkgs.gitMinimal}/bin";
    shell = "${pkgs.bash}/bin/bash";
    bwrap = "${pkgs.bubblewrap}/bin/bwrap";
    guidanceBin = "${extensions.guidance}/bin";
    paths = closure tools;
    verifierPython = "${pytest}/bin/python3";
    verifierPaths = closure (tools ++ [ pytest pkgs.gitMinimal ]);
    evidenceServer = "${pkgs.mcp-server-filesystem}/bin/mcp-server-filesystem";
    evidencePaths = closure [ pkgs.mcp-server-filesystem ];
    extensions = policy.extensions // {
      permissions = "${extensions.permissions}/src/index.ts";
      lsp = "${extensions.lsp}/extensions/pi-lsp/index.ts";
      nicobailon = "${extensions.nicobailon}/bundle/index.js";
      tintinweb = "${extensions.tintinweb}/src/index.ts";
      ponytail = "${extensions.ponytail}/skills/ponytail/SKILL.md";
      bridge = "${bridge}/src/index.ts";
    };
  }));
in pkgs.writeShellApplication {
  name = "pi-bench";
  passthru.runtime = cfg;
  # Only the disposable pane check needs the host's Herdr integration asset.
  passthru.nativeRuntime = pkgs.writeText "pi-native-runtime.json" (builtins.toJSON (policy // lib.optionalAttrs panes {
    herdr = pkgs.runCommand "pi-herdr-state.ts" {} ''
      cp ${herdrSource}/src/integration/assets/pi/herdr-agent-state.ts "$out"
    '';
  }));
  text = ''
    export PI_HARNESS_RUNTIME=${cfg}
    exec ${pkgs.python3}/bin/python3 -I -B ${../lib}/cli.py "$@"
  '';
}
