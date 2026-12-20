{ pkgs, extensions, runtime, panes ? false }:
let
  lookup = pkgs.writeShellScript "pi-role-lookup" ''
    export PIH_RUNTIME=${runtime}
    exec ${pkgs.python3}/bin/python3 -EB ${../pih}/native.py
  '';
in pkgs.runCommand "pi-native-roles" {} ''
  mkdir "$out"
  substitute ${../extensions/native.ts} "$out/index.ts" \
    --replace-fail '@lookup@' '${lookup}' \
    --replace-fail '@permissions@' '${extensions.permissions}/src/index.ts' \
    --replace-fail '@backend@' '${if panes then "herdr" else "portable"}' \
    --replace-fail '@delegate@' '${if panes then "${extensions.herdr-agents}/pi-extension/subagents/index.ts" else "${extensions.nicobailon}/bundle/index.js"}'
''
