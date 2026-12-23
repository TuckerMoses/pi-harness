{ pkgs, extensions, runtime, panes ? false, autoMode ? false, expandedRoles ? false, recovery ? false, capture ? false, todo ? false, memory ? false, bridge ? null, bench ? null, reviewClaude ? false, reviewer ? "luna", router ? "local", web ? null, sandbox ? null }:
assert !expandedRoles || autoMode;
assert sandbox == null || autoMode;
let
  # Only ship the policy library, not the benchmark runner or task fixtures.
  src = pkgs.lib.fileset.toSource {
    root = ../lib;
    fileset = pkgs.lib.fileset.unions ([
      ../lib/native.py ../lib/profiles.py ../lib/profiles.json ../lib/project.py ../lib/access.py
    ] ++ pkgs.lib.optional (bridge != null) ../lib/native_fable.py);
  };
  context = pkgs.lib.optionalAttrs recovery { recovery = ../extensions/recovery.ts; }
    // pkgs.lib.optionalAttrs capture { capture = ../extensions/capture.ts; }
    // pkgs.lib.optionalAttrs todo { todo = "${extensions.todo}/index.ts"; }
    // pkgs.lib.optionalAttrs memory { memory = ../extensions/memory.ts; };
  # The edit counter and the Lead's worker controls, with the registry both read.
  edits = pkgs.lib.fileset.toSource {
    root = ../.;
    fileset = pkgs.lib.fileset.unions [ ../extensions/edits.ts ../extensions/workers.ts ../lib/profiles.json ];
  };
  claude = pkgs.writeShellScript "pi-fable-child" ''
    export PI_HARNESS_RUNTIME=${runtime}
    exec ${pkgs.python3}/bin/python3 -EB ${src}/native_fable.py "$@"
  '';
  # Pin executable and settings sources. Never request paid long context: 5.6 includes
  # 1M without a surcharge, Fable stays at 200k.
  profiles = builtins.fromJSON (builtins.readFile ../lib/profiles.json);
  catalog = profiles.models;
  ids = builtins.toJSON (map (pkgs.lib.removePrefix "claude-bridge/")
    (builtins.filter (pkgs.lib.hasPrefix "claude-bridge/") (builtins.attrValues catalog)));
  small = builtins.toJSON (builtins.filter (id: !pkgs.lib.hasSuffix "-5-6" id) (builtins.fromJSON ids));
  fable = pkgs.runCommand "pi-native-fable" {} ''
    mkdir "$out"
    ln -s ${bridge}/node_modules "$out/node_modules"
    cp -r ${bridge}/{package.json,LICENSE,src} "$out/"
    chmod -R u+w "$out/src"
    substituteInPlace "$out/src/index.ts" \
      --replace-fail 'const config = loadConfig();' 'const config = {provider: {pathToClaudeCodeExecutable: "${claude}", strictMcpConfig: true, autoMemoryEnabled: false, systemPromptPreset: "claude_code", forceTwoHundredK: ${small}}};' \
      --replace-fail 'settingSources: ["user"]' 'settingSources: []' \
      --replace-fail 'models: registeredModels,' 'models: registeredModels.filter(m => ${ids}.includes(m.id)),' \
      --replace-fail '{ "replay-user-messages": null }' '{ "replay-user-messages": null, "disable-slash-commands": null }'
  '';
  auto = pkgs.runCommand "pi-auto-review.ts" {} ''
    substitute ${../extensions/automode.ts} "$out" \
      --replace-fail '@service@' '${extensions.permissions}/src/service.ts' \
      --replace-fail '@git@' '${pkgs.gitMinimal}/bin/git' \
      --replace-fail '@reviewer@' '${reviewer}' \
      --replace-fail '@decisions@' '${../extensions/decisions.ts}' \
      --replace-fail '@automode@' '${extensions.automode}/extensions'
  '';
  # Paths and commands only: the store is world-readable.
  boundary = pkgs.writeText "pi-sandbox.json" (builtins.toJSON {
    inherit (sandbox) writable hidden login outside;
    bwrap = "${pkgs.bubblewrap}/bin/bwrap";
    shell = "${pkgs.bash}/bin/bash";
    git = "${pkgs.gitMinimal}/bin/git";
    empty = "${pkgs.writeText "empty" ""}";
  });
  contained = pkgs.runCommand "pi-sandbox.ts" {} ''
    substitute ${../extensions/sandbox.ts} "$out" \
      --replace-fail '@analysis@' '${extensions.automode}/extensions/auto-mode/bash.ts' \
      --replace-fail '@routine@' '${auto}' \
      --replace-fail '@boundary@' '${boundary}'
  '';
  # What each role may do, not its prompt or model.
  grants = builtins.hashString "sha256" (builtins.toJSON {
    inherit (profiles) capabilities;
    roles = builtins.mapAttrs (_: role: { inherit (role) capabilities; children = role.children or []; }) profiles.roles;
  });
  lookup = pkgs.writeShellScript "pi-role-lookup" ''
    export PI_HARNESS_RUNTIME=${runtime}
    exec ${pkgs.python3}/bin/python3 -EB ${src}/native.py
  '';
in pkgs.runCommand "pi-native-roles" {} ''
  mkdir "$out"
  ${pkgs.lib.optionalString (router != "local") "echo ${pkgs.lib.escapeShellArg router} > $out/router"}
  substitute ${../extensions/native.ts} "$out/index.ts" \
    --replace-fail '@decisions@' '${if router == "local" then "" else "${../extensions/decisions.ts}"}' \
    --replace-fail '@bench@' '${if bench == null then "" else "${bench}/bin/pi-bench"}' \
    --replace-fail '@reviewClaude@' '${builtins.toJSON reviewClaude}' \
    --replace-fail '@auto@' '${if autoMode then "${auto}" else ""}' \
    --replace-fail '@sandbox@' '${if sandbox == null then "" else "${contained}"}' \
    --replace-fail '@expanded@' '${builtins.toJSON expandedRoles}' \
    --replace-fail '@grants@' '${grants}' \
    --replace-fail '@choices@' '${builtins.toJSON {
      roles = builtins.attrNames profiles.roles;
      catalog = pkgs.lib.filterAttrs (_: id: bridge != null || pkgs.lib.hasPrefix "openai/" id) catalog;
    }}' \
    --replace-fail '@edits@' '${edits}' \
    --replace-fail '@web@' '${if web == null then "" else "${web}/index.ts"}' \
    --replace-fail '@webRules@' '${builtins.toJSON (if web == null then null else {
      inherit (web) provider;
      inherit (profiles.packages.web) roles tools;
    })}' \
    --replace-fail '@context@' '${builtins.toJSON context}' \
    --replace-fail '@fable@' '${if bridge == null then "" else "${fable}/src/index.ts"}' \
    --replace-fail '@lookup@' '${lookup}' \
    --replace-fail '@permissions@' '${extensions.permissions}/src/index.ts' \
    --replace-fail '@backend@' '${if panes then "herdr" else "portable"}' \
    --replace-fail '@checks@' '${if panes then "${extensions.herdr-agents}/node_modules/@nubl/maestro/dist/maestro" else ""}' \
    --replace-fail '@delegate@' '${if panes then "${extensions.herdr-agents}/pi-extension/subagents/index.ts" else "${extensions.nicobailon}/bundle/index.js"}'
''
