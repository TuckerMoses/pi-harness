{ pkgs, extensions, runtime, panes ? false, autoMode ? false, recovery ? false, capture ? false, bridge ? null, router ? "local" }:
let
  # Only ship the policy library, not the benchmark runner or task fixtures.
  src = pkgs.lib.fileset.toSource {
    root = ../lib;
    fileset = pkgs.lib.fileset.unions ([
      ../lib/native.py ../lib/profiles.py ../lib/profiles.json ../lib/project.py ../lib/access.py
    ] ++ pkgs.lib.optional (bridge != null) ../lib/native_fable.py);
  };
  context = pkgs.lib.optionalAttrs recovery { recovery = ../extensions/recovery.ts; }
    // pkgs.lib.optionalAttrs capture { capture = ../extensions/capture.ts; };
  claude = pkgs.writeShellScript "pi-fable-child" ''
    export PI_HARNESS_RUNTIME=${runtime}
    exec ${pkgs.python3}/bin/python3 -EB ${src}/native_fable.py "$@"
  '';
  # Separate from the stock calibration bridge. Pin executable, settings sources
  # and the same non-[1m] model used for calibration; never read mutable config.
  fable = pkgs.runCommand "pi-native-fable" {} ''
    mkdir "$out"
    ln -s ${bridge}/node_modules "$out/node_modules"
    cp -r ${bridge}/{package.json,LICENSE,src} "$out/"
    chmod -R u+w "$out/src"
    substituteInPlace "$out/src/index.ts" \
      --replace-fail 'const config = loadConfig();' 'const config = {provider: {pathToClaudeCodeExecutable: "${claude}", strictMcpConfig: true, autoMemoryEnabled: false, systemPromptPreset: "claude_code", forceTwoHundredK: ["claude-fable-5-2"]}};' \
      --replace-fail 'settingSources: ["user"]' 'settingSources: []' \
      --replace-fail 'models: registeredModels,' 'models: registeredModels.filter(m => m.id === "claude-fable-5-2"),' \
      --replace-fail '{ "replay-user-messages": null }' '{ "replay-user-messages": null, "disable-slash-commands": null }'
  '';
  auto = pkgs.runCommand "pi-auto-review.ts" {} ''
    substitute ${../extensions/automode.ts} "$out" \
      --replace-fail '@service@' '${extensions.permissions}/src/service.ts' \
      --replace-fail '@automode@' '${extensions.automode}/extensions/auto-mode.ts'
  '';
  lookup = pkgs.writeShellScript "pi-role-lookup" ''
    export PI_HARNESS_RUNTIME=${runtime}
    exec ${pkgs.python3}/bin/python3 -EB ${src}/native.py
  '';
in pkgs.runCommand "pi-native-roles" {} ''
  mkdir "$out"
  ${pkgs.lib.optionalString (router != "local") "echo ${pkgs.lib.escapeShellArg router} > $out/router"}
  substitute ${../extensions/native.ts} "$out/index.ts" \
    --replace-fail '@decisions@' '${if router == "local" then "" else "${../extensions/decisions.ts}"}' \
    --replace-fail '@auto@' '${if autoMode then "${auto}" else ""}' \
    --replace-fail '@context@' '${builtins.toJSON context}' \
    --replace-fail '@fable@' '${if bridge == null then "" else "${fable}/src/index.ts"}' \
    --replace-fail '@lookup@' '${lookup}' \
    --replace-fail '@permissions@' '${extensions.permissions}/src/index.ts' \
    --replace-fail '@backend@' '${if panes then "herdr" else "portable"}' \
    --replace-fail '@delegate@' '${if panes then "${extensions.herdr-agents}/pi-extension/subagents/index.ts" else "${extensions.nicobailon}/bundle/index.js"}'
''
