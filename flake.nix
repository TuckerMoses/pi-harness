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
      project = import ./nix/policy.nix { inherit pkgs extensions; };
      preview = pkgs.lib.genAttrs [ "user" "frontend" ] (profile: import ./nix/browser.nix {
        inherit pkgs pi profile; preview = true;
      });
      runtime = { inherit pkgs pi extensions bridge project;
        herdrSource = unstable.legacyPackages.${system}.herdr.src;
      };
      bench = import ./nix/runtime.nix runtime;
      native = import ./nix/native.nix { inherit pkgs extensions; runtime = bench.nativeRuntime; };
      native-fable = import ./nix/native.nix { inherit pkgs extensions bridge; runtime = bench.nativeRuntime; };
      mixed = import ./nix/runtime.nix (runtime // { panes = true; claudeEnabled = true; modelPreset = "claude"; });
      autoProject = import ./nix/policy.nix { inherit pkgs extensions; autoMode = true; };
      autoRuntime = import ./nix/runtime.nix (runtime // { project = autoProject; });
      autoNative = import ./nix/native.nix { inherit pkgs extensions; runtime = autoRuntime.nativeRuntime; autoMode = true; };
      expanded = { autoMode = true; expandedRoles = true; };
      expandedProject = import ./nix/policy.nix (expanded // { inherit pkgs extensions; });
      expandedRuntime = import ./nix/runtime.nix (runtime // { project = expandedProject; });
      expandedNative = import ./nix/native.nix (expanded // { inherit pkgs extensions; runtime = expandedRuntime.nativeRuntime; router = "gemini"; });
      baseline = { capture = true; recovery = true; };
      baselineProject = import ./nix/policy.nix (baseline // { inherit pkgs extensions; });
      baselineRuntime = import ./nix/runtime.nix (runtime // { project = baselineProject; });
      nativeBaseline = import ./nix/native.nix (baseline // { inherit pkgs extensions; runtime = baselineRuntime.nativeRuntime; });
      worker = expanded // { panes = true; capture = true; };
      workerProject = import ./nix/policy.nix (worker // { inherit pkgs extensions; });
      workerRuntime = import ./nix/runtime.nix (runtime // { project = workerProject; panes = true; });
      workerNative = import ./nix/native.nix (worker // { inherit pkgs extensions; runtime = workerRuntime.nativeRuntime; });
      # The same policy: the sandbox is not part of it.
      sandboxNative = import ./nix/native.nix (worker // { inherit pkgs extensions; runtime = workerRuntime.nativeRuntime;
        sandbox = { writable = [ "~/shared" ]; hidden = [ "~/.private" ]; login = [ "~/bin/commit.sh" ]; outside = [ "outside-fixture" ]; };
      });
      tasksProject = import ./nix/policy.nix { inherit pkgs extensions; todo = true; };
      tasksRuntime = import ./nix/runtime.nix (runtime // { project = tasksProject; });
      nativeTasks = import ./nix/native.nix { inherit pkgs extensions; todo = true; runtime = tasksRuntime.nativeRuntime; };
      # The Researcher's web tools. Only this fixture may read one loopback address.
      web = provider: import ./nix/web.nix { inherit pkgs extensions provider; };
      fixtureWeb = import ./nix/web.nix { inherit pkgs extensions; provider = "exa"; loopback = [ "127.0.0.2/32" ]; };
      research = panes: let
        project = import ./nix/policy.nix { inherit pkgs extensions panes; web = fixtureWeb; };
        native = import ./nix/native.nix {
          inherit pkgs extensions panes; web = fixtureWeb;
          runtime = (import ./nix/runtime.nix (runtime // { inherit project panes; })).nativeRuntime;
        };
      in "${native}:${project}";
      # Herdr, so the tests can start a real worker; auto review, so they can read what the reviewer gets.
      memory = { memory = true; recovery = true; autoMode = true; panes = true; };
      memoryProject = import ./nix/policy.nix (memory // { inherit pkgs extensions; });
      memoryRuntime = import ./nix/runtime.nix (runtime // { project = memoryProject; panes = true; });
      nativeMemory = import ./nix/native.nix (memory // { inherit pkgs extensions; runtime = memoryRuntime.nativeRuntime; });
      fixturePackages = import ./nix/pi-packages-fixture.nix {
        inherit pkgs pi;
        extensions = { pi-harness = "${nativeBaseline}"; pi-tidy = "${extensions.pi-tidy}"; };
      };
    in {
      homeManagerModules.default = import ./nix/home.nix { inherit runtime preview; };
      checks.${system} = {
        harness = pkgs.runCommand "pi-harness-check" {} ''
        export HOME="$TMPDIR/home" PYTHONPATH=${./lib}
        mkdir -p "$HOME"
        export PI_HARNESS_RUNTIME=${bench.runtime} TEST_BENCH=${bench}/bin/pi-bench TEST_NATIVE=${native} TEST_LOW=${./extensions/low-verbosity.ts}
        export TEST_FABLE_NATIVE=${native-fable} TEST_AUTOCOMPACT=${import ./nix/autocompact.nix { inherit pkgs; }}
        export TEST_MIXED=${import ./nix/native.nix { inherit pkgs extensions bridge; panes = true; runtime = mixed.nativeRuntime; bench = mixed; }}
        export TEST_AUTO=${autoNative} TEST_AUTO_PROJECT=${autoProject}
        export TEST_EXPANDED=${expandedNative} TEST_EXPANDED_PROJECT=${expandedProject}
        export TEST_DECISIONS=${import ./nix/native.nix { inherit pkgs extensions; runtime = bench.nativeRuntime; router = "gemini"; }}
        export TEST_BASELINE=${nativeBaseline} TEST_BASELINE_PROJECT=${baselineProject}
        export TEST_RESEARCH=${research false} TEST_RESEARCH_PANES=${research true}
        export TEST_WEB_FIXTURE=${fixtureWeb} TEST_WEB_EXA=${web "exa"} TEST_WEB_OPENAI=${web "openai"}
        export TEST_TASKS=${nativeTasks} TEST_TASKS_PROJECT=${tasksProject}
        export TEST_WORKER=${workerNative} TEST_WORKER_PROJECT=${workerProject}
        export TEST_MEMORY=${nativeMemory} TEST_MEMORY_PROJECT=${memoryProject}
        export TEST_SANDBOX=${sandboxNative}
        export TEST_TODO=${./extensions/todo-compact.ts} TEST_BTW=${extensions.pi-btw}
        export TEST_PI_PKG=${fixturePackages.command}/bin/pi-pkg TEST_PI_PACKAGES=${fixturePackages.tree}
        export TEST_PI_BUILDER=${./nix/pi-packages.mjs} TEST_PI_ROOT=${pi} TEST_NODE=${pkgs.nodejs_24}/bin/node
        export TEST_HERDR_AGENTS=${extensions.herdr-agents}
        export JOURNEY_LIB=${./lib} SHOP_LAB=${./benchmarks/shopping.py} TEST_JOURNEY=${./benchmarks/journey.py}
        export TEST_PYRIGHT=${pkgs.pyright}/bin/pyright-langserver
        export TEST_WEB=${extensions.web}/dist/index.js
        export TEST_INTERCOM=${extensions.intercom}/index.ts
        export TEST_CONTEXT=${extensions.context}/pi/index.js
        export TEST_BILLION=${extensions.billion}/dist/agent/billion-context.js
        export TEST_FOLD=${./extensions/fold-reads.ts} TEST_RENDER=${extensions.pi-better-render} TEST_TIDY=${extensions.pi-tidy}
        ${pkgs.python3.withPackages (p: [ p.pyte ])}/bin/python3 -B ${./tests}/run.py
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
        inherit pi bridge native native-fable;
        pi-bench = bench;
        pi-bench-browser = import ./nix/runtime.nix (runtime // { inherit preview; });
        native-herdr = let
          paneProject = import ./nix/policy.nix { inherit pkgs extensions; panes = true; };
          paneRuntime = import ./nix/runtime.nix (runtime // { project = paneProject; panes = true; });
        in import ./nix/native.nix { inherit pkgs extensions; panes = true; runtime = paneRuntime.nativeRuntime; };
        browser-preview-user = preview.user;
        browser-preview-frontend = preview.frontend;
        context-lab = import ./nix/context.nix { inherit pkgs pi extensions bench; };
        shopping-reference = import ./nix/shopping.nix { inherit pkgs bench; };
        shopping-journey = import ./nix/shopping.nix { inherit pkgs bench; navigate = true; };
        browser-user = import ./nix/browser.nix { inherit pkgs pi; profile = "user"; };
        browser-frontend = import ./nix/browser.nix { inherit pkgs pi; profile = "frontend"; };
        browser-smoke = import ./nix/browser.nix { inherit pkgs pi; };
        browser-control = import ./nix/browser.nix { inherit pkgs pi; control = true; };
        default = native;
      };
    };
}
