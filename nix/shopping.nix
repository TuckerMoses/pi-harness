{ pkgs, bench, navigate ? false }:
let
  inherit (pkgs) lib;
  tasks = pkgs.fetchurl {
    url = "https://raw.githubusercontent.com/ServiceNow/WebArena-Verified/6473f72db5dcefc97b5725b59e734504edc28a21/assets/dataset/webarena-verified.json";
    hash = "sha256-1lJ1ZggUZjN1Ao6QF+H5KePDgyEEGxJXleJxO1IkPTA=";
  };
  fonts = pkgs.writeText "fonts.conf" ''
    <fontconfig><dir>${pkgs.dejavu_fonts}/share/fonts</dir><cachedir>/tmp/font-cache</cachedir></fontconfig>
  '';
  tools = [ pkgs.bash pkgs.nodejs_24 pkgs.coreutils ];
  closure = pkgs.closureInfo { rootPaths = tools ++ [ pkgs.chromium pkgs.playwright-driver pkgs.dejavu_fonts ]; };
  driver = pkgs.writeShellScript "shopping-driver" ''
    set -eu
    mounts=()
    while IFS= read -r path; do mounts+=(--ro-bind "$path" "$path"); done < ${closure}/store-paths
    exec ${pkgs.bubblewrap}/bin/bwrap --unshare-user --uid 1000 --gid 1000 \
      --unshare-ipc --unshare-pid --unshare-uts --new-session --die-with-parent \
      --clearenv --setenv HOME /tmp/home --setenv LANG C.UTF-8 --setenv TZ UTC \
      --setenv PATH ${lib.makeBinPath tools} --setenv FONTCONFIG_FILE /etc/fonts/fonts.conf \
      --setenv BROWSER_BIN ${lib.getExe pkgs.chromium} --setenv PLAYWRIGHT ${pkgs.playwright-driver}/index.mjs \
      --proc /proc --dev /dev --size 536870912 --tmpfs /tmp --dir /tmp/home \
      --ro-bind ${fonts} /etc/fonts/fonts.conf --ro-bind ${tasks} /tasks.json \
      --ro-bind ${../benchmarks/shopping.mjs} /driver.mjs \
      ${lib.optionalString navigate "--ro-bind ${../benchmarks/coordinates.mjs} /coordinates.mjs"} \
      "''${mounts[@]}" --chdir /tmp \
      -- ${lib.getExe pkgs.nodejs_24} /driver.mjs "$1" ${if navigate then "navigate" else "</dev/null"}
  '';
in pkgs.writeShellApplication {
  name = if navigate then "shopping-journey" else "shopping-reference";
  runtimeInputs = [ pkgs.podman pkgs.util-linux pkgs.coreutils ];
  text = ''
    export SHOP_DRIVER=${driver}
    ${if navigate then ''
      export PI_HARNESS_RUNTIME=${bench.runtime} JOURNEY_LIB=${../lib} SHOP_LAB=${../benchmarks/shopping.py}
      exec ${pkgs.python3}/bin/python3 -I -B ${../benchmarks/journey.py} "$@"
    '' else ''
      exec ${pkgs.python3}/bin/python3 -I -B ${../benchmarks/shopping.py} "$@"
    ''}
  '';
}
