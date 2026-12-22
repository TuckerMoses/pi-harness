# Pi packages the owner adds with pi-pkg. Each subdirectory of `directory` holds a generated
# package.json with one exact dependency, and the package-lock.json whose hashes are the pins.
{ pkgs, pi, directory ? null, extensions ? {}, reserved ? [], locks ? null, sources ? {} }:
let
  inherit (pkgs) lib;
  # pi-pkg leaves a directory that has other files in it, so only package.json marks a package.
  folders = if directory == null || !builtins.pathExists directory then []
    else builtins.filter (folder: builtins.pathExists (directory + "/${folder}/package.json"))
      (builtins.attrNames (lib.filterAttrs (_: type: type == "directory") (builtins.readDir directory)));
  # Tests give `locks` and local `sources`; the module only ever gives `directory`.
  found = if locks != null then locks else map (folder: {
    package = lib.importJSON (directory + "/${folder}/package.json");
    packageLock = lib.importJSON (directory + "/${folder}/package-lock.json");
  }) folders;
  load = { package, packageLock }:
    let
      name = lib.head (builtins.attrNames package.dependencies);
      version = package.dependencies.${name};
    in
      assert lib.assertMsg (builtins.length (builtins.attrNames package.dependencies) == 1
        && packageLock.packages."node_modules/${name}".version == version)
        "${name}: package.json and package-lock.json disagree; use pi-pkg to change them";
      { inherit name version;
        root = "${modules { inherit package packageLock; }}/node_modules/${name}";
      };
  modules = lock: pkgs.importNpmLock.buildNodeModules (lock // {
    nodejs = pkgs.nodejs_24;
    derivationArgs = {
      # Fetched tarballs only: no install scripts, and Pi's peers stay Pi's.
      env = { npm_config_ignore_scripts = "true"; npm_config_legacy_peer_deps = "true"; };
      npmDeps = pkgs.importNpmLock.importNpmLock (lock // { packageSourceOverrides = sources; });
    };
  });
  packages = map load found;
  spec = pkgs.writeText "pi-packages.json" (builtins.toJSON { inherit pi packages extensions reserved; });
  builder = "${pkgs.nodejs_24}/bin/node ${./pi-packages.mjs} ${spec}";
in {
  names = map (p: p.name) packages;
  # `check AGENT_DIR` starts Pi with this tree and the owner's own extensions; pi-pkg runs it
  # before a switch, outside the build sandbox.
  tree = pkgs.runCommand "pi-packages" {} ''
    ${builder} "$out"
    cat > "$out/check" <<EOF
    #!${pkgs.runtimeShell}
    exec ${builder} "$out" "\$1"
    EOF
    chmod +x "$out/check"
  '';
  command = pkgs.writeShellApplication {
    name = "pi-pkg";
    # Prefixed, not replaced: nix, git and highwind-switch come from the user's PATH.
    runtimeInputs = with pkgs; [ coreutils findutils gawk gnugrep gnused jq nodejs_24 ];
    text = builtins.readFile ./pi-pkg.sh;
    meta.description = "Add or remove Pi packages in a Home Manager flake, then switch";
  };
}
