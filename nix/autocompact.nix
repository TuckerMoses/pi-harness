{ pkgs }:
pkgs.runCommand "pi-autocompact.ts" {} ''
  substitute ${../extensions/autocompact.ts} "$out" \
    --replace-fail '@models@' ${pkgs.lib.escapeShellArg (builtins.toJSON (builtins.fromJSON (builtins.readFile ../lib/profiles.json)).models)}
''
