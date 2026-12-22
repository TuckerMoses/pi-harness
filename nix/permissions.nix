# Upstream uses a pnpm monorepo. The published extension has five JS/WASM
# dependencies; no need to execute native addon install hooks or fetch dev tools.
{ pkgs }:
let
  dist = name: version: hash: pkgs.fetchurl {
    url = "https://registry.npmjs.org/${name}/-/${builtins.baseNameOf name}-${version}.tgz";
    inherit hash;
  };
  deps = {
    jsonc-parser = dist "jsonc-parser" "3.3.1" "sha512-HUgH65KyejrUFPvHFPbqOY0rsFip3Bo5wb4ngvdi1EpCYWUQDC5V+Y7mZws+DLkr4M//zQJoanu1SP+87Dv1oQ==";
    tree-sitter-bash = dist "tree-sitter-bash" "0.25.1" "sha512-7hMytuYIMoXOq24yRulgIxthE9YmggZIOHCyPTTuJcu6EU54tYD+4G39cUb28kxC6jMf/AbPfWGLQtgPTdh3xw==";
    web-tree-sitter = dist "web-tree-sitter" "0.26.9" "sha512-YJwSHANl6XFgeEjB8nitgj0qZYt5gkIesJ4w2srS2wcLB4GUa4xcOkM0YaMsU6WNR53YVIkDSY7Ej4pf3IXtCA==";
    yaml = dist "yaml" "2.9.0" "sha512-2AvhNX3mb8zd6Zy7INTtSpl1F15HW6Wnqj0srWlkKLcpYl/gMIMJiyuGq2KeI2YFxUPjdlB+3Lc10seMLtL4cA==";
    zod = dist "zod" "4.6.7" "sha512-g8W2D2kU6a8untc053fX1uVBKzM7yqAxW/3zwk83+6RyF2+SKOuV+c0wBDhUwzV1PaGapmZH+rmcUzPf+3CGwg==";
  };
  src = dist "@gotgenes/pi-permission-system" "54.1.0" "sha512-xUmQylwUSemM3OMXNAJWJg/ckOujyKBxj4QI0BkXV4BKzzDexQJDRlxyQbBoioEPcvVa2ocCQdoFAykEBU9emQ==";
in pkgs.runCommand "pi-permission-system-54.1.0" {} (''
  mkdir -p "$out"
  tar -xf ${src} -C "$out" --strip-components=1
'' + pkgs.lib.concatStrings (pkgs.lib.mapAttrsToList (name: file: ''
  mkdir -p "$out/node_modules/${name}"
  tar -xf ${file} -C "$out/node_modules/${name}" --strip-components=1
'') deps) + ''
  # Upstream never lets an authorizer allow a path outside the workspace. Automatic
  # review is meant to decide those, so relax that family only. The path family, which
  # holds credentials and conversations, stays beyond the reviewer.
  substituteInPlace "$out/src/authority/delegation-envelope.ts" --replace-fail '  "external_directory",
  "path",
' '  "path",
'
  test -s "$out/node_modules/tree-sitter-bash/tree-sitter-bash.wasm"
  test -s "$out/node_modules/web-tree-sitter/web-tree-sitter.wasm"
'')
