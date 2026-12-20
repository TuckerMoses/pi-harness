{ pkgs, pi, browser ? pkgs.chromium, control ? false, profile ? null, preview ? false }:
assert builtins.elem profile [ null "user" "frontend" ];
assert !preview || (profile != null && !control);
let
  inherit (pkgs) lib;
  test = profile == null;
  name = if preview then "browser-preview-${profile}" else if !test then "browser-${profile}"
    else if control then "browser-control" else "browser-smoke";
  usage = if preview then "PUBLIC_DIRECTORY" else if test then "> result.png" else "(MCP stdio only)";
  bwrap = "${pkgs.bubblewrap}/bin/bwrap";
  # The preview helper consumes the path and execs bwrap with a sealed FD.
  launch = if preview then ''${pkgs.python3}/bin/python3 -I -B -S ${../browser/snapshot.py} "$2" ${bwrap}'' else bwrap;
  tools = [ pkgs.bash pkgs.coreutils pkgs.nodejs_24 ];
  # Reject an unsafe launch before exec, even if the MCP defaults change.
  guarded = pkgs.writeShellScript "sandboxed-browser" ''
    pipe=false
    profile=false
    for arg in "$@"; do
      case "$arg" in
        --no-sandbox*|--disable-*sandbox*|--single-process*|--remote-debugging-port*)
          echo 'refused unsafe browser arguments' >&2; exit 1 ;;
        --remote-debugging-pipe) pipe=true ;;
        --user-data-dir=/tmp/*) profile=true ;;
      esac
    done
    if [[ $pipe != true || $profile != true ]]; then
      echo 'expected a DevTools pipe and a temporary profile' >&2
      exit 1
    fi
    exec ${lib.getExe browser} "$@"
  '';
  # Reuse the locked TypeScript SDK bundled with the evidence dependency.
  # No filesystem server is started or put on PATH.
  sdk = "${pkgs.mcp-server-filesystem}/lib/node_modules/@modelcontextprotocol/servers/node_modules/@modelcontextprotocol/sdk/dist/esm";
  roots = tools ++ [ guarded pkgs.dejavu_fonts pkgs.mcp-server-filesystem ]
    ++ lib.optional (test || !control) pi ++ lib.optional (!control) pkgs.playwright-mcp;
  closure = pkgs.closureInfo { rootPaths = roots; };
  fonts = pkgs.writeText "fonts.conf" ''
    <fontconfig>
      <dir>${pkgs.dejavu_fonts}/share/fonts</dir>
      <cachedir>/tmp/font-cache</cachedir>
    </fontconfig>
  '';
  driver = if control then ../browser/control.mjs else ../browser/playwright.mjs;
  args = lib.optionals (test || !control) [
    "--setenv" "PI_MCP" "${pi}/lib/node_modules/pi-monorepo/node_modules/@earendil-works/pi-mcp/dist/index.js"
  ] ++ lib.optionals (!control) [
    "--setenv" "PLAYWRIGHT_MCP" "${pkgs.playwright-mcp}/lib/node_modules/playwright-mcp-internal/index.js"
    "--ro-bind" "${../browser/playwright-server.mjs}" "/app/playwright-server.mjs"
  ] ++ lib.optionals preview [
    "--setenv" "BROWSER_PREVIEW" "1"
  ] ++ lib.optionals (!preview) [
    "--ro-bind" "${../browser/site.html}" "/app/site.html"
  ] ++ lib.optionals test [
    "--setenv" "PI_BIN" "${pi}/bin/pi" "--setenv" "PI_OFFLINE" "1"
    "--ro-bind" "${../browser/smoke.mjs}" "/app/smoke.mjs"
  ];
in pkgs.writeShellApplication {
  inherit name;
  text = ''
    if [[ $# != ${if preview then "1" else "0"} || -t 1 ]]; then
      echo 'usage: ${name} ${usage}' >&2
      exit 2
    fi
    mounts=()
    while IFS= read -r path; do
      mounts+=(--ro-bind "$path" "$path")
    done < ${closure}/store-paths
    # Chromium needs nested user namespaces for its own renderer sandbox.
    run() {
      ${pkgs.coreutils}/bin/timeout --foreground -k 3 ${if preview then "180" else "40"} \
        ${launch} \
        --unshare-user --unshare-all --new-session --die-with-parent --hostname fixture \
        --clearenv --setenv HOME /tmp/home --setenv LANG C.UTF-8 \
        --setenv PATH ${lib.makeBinPath tools} --setenv FONTCONFIG_FILE /etc/fonts/fonts.conf \
        --setenv BROWSER_BIN ${guarded} --setenv BROWSER_PROFILE "$1" \
        --setenv HOST_NET "$(${pkgs.coreutils}/bin/readlink /proc/self/ns/net)" \
        --setenv MCP_SDK ${sdk} ${lib.escapeShellArgs args} \
        --proc /proc --dev /dev --size 268435456 --tmpfs /tmp --dir /tmp/home \
        --ro-bind ${fonts} /etc/fonts/fonts.conf \
        --ro-bind ${../browser/server.mjs} /app/server.mjs --ro-bind ${driver} /app/driver.mjs \
        --ro-bind ${../browser/fixture.mjs} /app/fixture.mjs \
        "''${mounts[@]}" --chdir /tmp -- ${lib.getExe pkgs.nodejs_24} /app/${if test then "smoke" else "server"}.mjs
    }
    ${if test then ''
      run user </dev/null >/dev/null
      run frontend </dev/null
    '' else if preview then ''run ${profile} "$1"'' else "run ${profile}"}
  '';
}
