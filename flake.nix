{
  description = "Role profiles and reproducible trials for Pi";
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/048a61b1bf7f1d58f3103da0f7f4b2da8e5c261c";
  inputs.unstable.url = "github:NixOS/nixpkgs/23bf3288d87fd6d46b0f2ef6e7050b770839f5d6";
  outputs = { self, nixpkgs, unstable }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
      pi = unstable.legacyPackages.${system}.pi-coding-agent;
      extensions = import ./nix/extensions.nix { inherit pkgs; };
      bridge = import ./nix/bridge.nix { inherit pkgs pi; };
      team = import ./nix/team.nix { inherit pkgs extensions; };
      project = import ./nix/team.nix { inherit pkgs extensions; project = true; };
      preview = pkgs.lib.genAttrs [ "user" "frontend" ] (profile: import ./nix/browser.nix {
        inherit pkgs pi profile; preview = true;
      });
      runtime = { inherit pkgs pi extensions bridge team project;
        herdrSource = unstable.legacyPackages.${system}.herdr.src;
      };
      pih = import ./nix/runtime.nix runtime;
      native = import ./nix/native.nix { inherit pkgs extensions; runtime = pih.runtime; };
      native-fable = import ./nix/native.nix { inherit pkgs extensions bridge; runtime = pih.runtime; };
      pih-work = import ./nix/runtime.nix (runtime // { inherit preview; });
      baseline = { capture = true; recovery = true; };
      baselineProject = import ./nix/team.nix (baseline // { inherit pkgs extensions; project = true; });
      baselineRuntime = import ./nix/runtime.nix (runtime // { project = baselineProject; });
      nativeBaseline = import ./nix/native.nix (baseline // { inherit pkgs extensions; runtime = baselineRuntime.runtime; });
    in {
      homeManagerModules.default = import ./nix/home.nix { inherit runtime preview; };
      checks.${system} = {
        harness = pkgs.runCommand "pi-harness-check" {} ''
        export HOME="$TMPDIR/home" PYTHONPATH=${./pih}
        mkdir -p "$HOME"
        export PIH_RUNTIME=${pih.runtime} TEST_NATIVE=${native} TEST_LOW=${./extensions/low-verbosity.ts}
        export TEST_FABLE_NATIVE=${native-fable}
        export TEST_BASELINE=${nativeBaseline} TEST_BASELINE_PROJECT=${baselineProject}
        export TEST_TODO=${./extensions/todo-compact.ts} TEST_BTW=${extensions.btw-pi}/extensions/btw.ts
        export JOURNEY_LIB=${./pih} SHOP_LAB=${./benchmarks/shopping.py} TEST_JOURNEY=${./benchmarks/journey.py}
        export TEST_PYRIGHT=${pkgs.pyright}/bin/pyright-langserver
        export TEST_WEB=${extensions.web}/dist/index.js
        export TEST_INTERCOM=${extensions.intercom}/index.ts
        export TEST_CONTEXT=${extensions.context}/pi/index.js
        export TEST_BILLION=${extensions.billion}/dist/agent/billion-context.js
        ${pkgs.python3}/bin/python3 -B -m unittest discover -s ${./tests} -v
        touch "$out"
      '';
        intercom = pkgs.runCommand "pi-intercom-routing-check" {} ''
        export HOME="$TMPDIR/home" PI_CODING_AGENT_DIR="$TMPDIR/agent"
        mkdir "$HOME" "$PI_CODING_AGENT_DIR"
        loader=${pkgs.tsx}/lib/tsx/dist/loader.mjs
        timeout 30 ${pkgs.nodejs_24}/bin/node --import "$loader" ${./tests/intercom.mjs} ${extensions.intercom} "$loader"
        touch "$out"
      '';
      };
      packages.${system} = extensions // {
        inherit pi bridge pih pih-work team project native native-fable;
        native-herdr = let
          paneProject = import ./nix/team.nix { inherit pkgs extensions; project = true; panes = true; };
          paneRuntime = import ./nix/runtime.nix (runtime // { project = paneProject; });
        in import ./nix/native.nix { inherit pkgs extensions; panes = true; runtime = paneRuntime.runtime; };
        browser-preview-user = preview.user;
        browser-preview-frontend = preview.frontend;
        context-lab = import ./nix/context.nix { inherit pkgs pi extensions pih; };
        shopping-reference = import ./nix/shopping.nix { inherit pkgs pih; };
        shopping-journey = import ./nix/shopping.nix { inherit pkgs pih; navigate = true; };
        browser-user = import ./nix/browser.nix { inherit pkgs pi; profile = "user"; };
        browser-frontend = import ./nix/browser.nix { inherit pkgs pi; profile = "frontend"; };
        browser-smoke = import ./nix/browser.nix { inherit pkgs pi; };
        browser-control = import ./nix/browser.nix { inherit pkgs pi; control = true; };
        default = pih;
      };
    };
}
