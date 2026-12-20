# Pin the published tarball, the matching upstream dependency graph and the
# resulting offline npm cache. Pi supplies its own peers; never run postinstall.
{ pkgs }:
let
  npm = { pname, version, url, hash, repo, rev, lockHash, npmDepsHash }:
    let
      lock = pkgs.fetchurl {
        url = "https://raw.githubusercontent.com/${repo}/${rev}/package-lock.json";
        hash = lockHash;
      };
    in pkgs.buildNpmPackage {
      inherit pname version npmDepsHash;
      src = pkgs.fetchurl { inherit url hash; };
      postPatch = ''
        ${pkgs.jq}/bin/jq 'del(.devDependencies, .peerDependencies, .scripts)' package.json > manifest
        mv manifest package.json
        ${pkgs.jq}/bin/jq --slurpfile manifest package.json '
          .version = $manifest[0].version | .packages[""] = $manifest[0] |
          .packages |= with_entries(select(.value.dev != true and .value.peer != true))
        ' ${lock} > package-lock.json
      '';
      npmFlags = [ "--ignore-scripts" "--legacy-peer-deps" ];
      dontNpmBuild = true;
      installPhase = ''
        mkdir -p "$out"
        cp -r . "$out/"
      '';
    };
in {
  nicobailon = npm {
    pname = "pi-subagents";
    version = "0.90.0";
    url = "https://registry.npmjs.org/pi-subagents/-/pi-subagents-0.90.0.tgz";
    hash = "sha512-C8fc4uXluFCiE9GhTlepSeYPOCZ44v4DfUMa8KTy7DS/6YKGay+ap96d7BzenlkUlM17dnlLUtbB5DlDJOMJ5Q==";
    repo = "nicobailon/pi-subagents";
    rev = "f8248a7d0851df3dec8313764bd0be89d261003d";
    lockHash = "sha256-1Eqv4mvGW2dCPURbIOUt3JWOcjQuX39TXSO49RJdNmM=";
    npmDepsHash = "sha256-GEzj4mQ5Fs2uUBWDWy6M6cO+taCfJQifBTIuR0YXl3w=";
  };
  tintinweb = npm {
    pname = "tintinweb-pi-subagents";
    version = "0.27.0";
    url = "https://registry.npmjs.org/@tintinweb/pi-subagents/-/pi-subagents-0.27.0.tgz";
    hash = "sha512-Nc9O2oKzL4zN0YW4i80MWfzoNi3FdFHjanYD/GiLQKY2V5fNsA3TOJB6wIzVW4cDN+rwLaxytZ0TyASY9XZUQw==";
    repo = "tintinweb/pi-subagents";
    rev = "932d68939b89f6c2a2fa05b1e3d880870aa51fc7";
    lockHash = "sha256-w1l8V2l6o5+mbDLdOjTSNf25cvhPSJidCz6Vn/89hK4=";
    npmDepsHash = "sha256-0X/28IERytEUP/KUKPJKjkAgMjH/uEYDSFxb2mnzp/E=";
  };
  intercom = pkgs.runCommand "pi-intercom-0.19.0" {
    src = pkgs.fetchurl {
      url = "https://registry.npmjs.org/pi-intercom/-/pi-intercom-0.19.0.tgz";
      hash = "sha512-JFvJl8ZhYovzcucOAUeXqXhraFS8bQZQykMwDKzO+h+U3PqxGEBVusox3FM1swMK26NtwfU9MAy3pNcJC+wefg==";
    };
  } ''
    mkdir -p "$out/node_modules"
    tar -xf "$src" -C "$out" --strip-components=1
    # broker/spawn.ts supports this explicit loader path; no npx downloads.
    ln -s ${pkgs.tsx}/lib/tsx "$out/node_modules/tsx"
    test -f "$out/node_modules/tsx/dist/loader.mjs"
  '';
  ponytail = pkgs.runCommand "ponytail-5.4.0" {
    src = pkgs.fetchurl {
      url = "https://registry.npmjs.org/@dietrichgebert/ponytail/-/ponytail-5.4.0.tgz";
      hash = "sha512-OF8l9fZ2/Dk01nxqDhS3C2qZOILIoSBdj261tP/og7P/UnJ1+AvaDedG9swL3KoNE//C6RqOqpXfr5gYJuqfig==";
    };
  } ''
    mkdir -p "$out"
    tar -xf "$src" -C "$out" --strip-components=1 package/skills/ponytail
    test -s "$out/skills/ponytail/SKILL.md"
  '';
}
