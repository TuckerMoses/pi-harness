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
          .packages |= with_entries(select(.value.dev != true and .value.peer != true and .value.link != true))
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
  # Child sessions do not inherit the primary permission hooks. Keep the overlay
  # and branch history but no child tools, package installs or remote workspaces.
  pi-btw = let
    registry = builtins.fromJSON (builtins.readFile ../lib/profiles.json);
    ids = prefix: builtins.toJSON (map (pkgs.lib.removePrefix prefix)
      (builtins.filter (pkgs.lib.hasPrefix prefix) (builtins.attrValues registry.models)));
  in pkgs.runCommand "pi-btw-0.11.0" {
    src = pkgs.fetchurl {
      url = "https://registry.npmjs.org/pi-btw/-/pi-btw-0.11.0.tgz";
      hash = "sha512-Y833FA+zv/GRlbaCsMORc0zV1RWssgg7vzMHKd69FQnaCmVlbA63r3KXcnbw6vWIt19N1yt5slXI+cLUfaPG+A==";
    };
  } ''
    tar xf "$src" --strip-components=1
    patch -p1 --fuzz=0 < ${./pi-btw.patch}
    substituteInPlace extensions/btw.ts --replace-fail '@models@' '${ids "openai/"}' \
      --replace-fail '@claude@' '${ids "claude-bridge/"}'
    mkdir "$out"
    cp LICENSE extensions/btw-*.ts "$out/"
    cp extensions/btw.ts "$out/index.ts"
  '';
  # Tidy owns turn and tool folding; leave assistant code blocks to the
  # Markdown renderer. Keep errors and worker notices individually visible.
  pi-tidy = let
    defaults = builtins.toJSON {
      collapseTurns = "afterRun";
      userMessageStyle = "off";
      finalReplyStyle = "off";
      icons = false;
      codeBlocks = false;
      hexSwatches = false;
      renderLatex = false;
      dedupeErrors = false;
      hideJobNotifications = false;
    };
  in pkgs.runCommand "pi-tidy-0.14.2" {
    src = pkgs.fetchurl {
      url = "https://registry.npmjs.org/pi-tidy/-/pi-tidy-0.14.2.tgz";
      hash = "sha512-tm1L3FuprvrdG+IIe4v02oqsTpPY+E4+mBM/FNF6WCk3h2d168Um6BDX8UtooN9KOwR+F7z20xfP7fUaC/s4jQ==";
    };
  } ''
    mkdir "$out"
    tar xf "$src" --strip-components=1 -C "$out"
    cd "$out"
    # Use the same directory entry point as other managed Pi extensions.
    mv package.json upstream-package.json
    substituteInPlace src/config.ts \
      --replace-fail 'function parseConfig(toolbox: any): TidyConfig {' 'function parseConfig(toolbox: any): TidyConfig { toolbox = { ...${defaults}, ...toolbox };' \
      --replace-fail 'writeFileSync(temp, `''${JSON.stringify(nextRoot, null, 2)}\n`, "utf-8");' 'writeFileSync(temp, `''${JSON.stringify(nextRoot, null, 2)}\n`, { encoding: "utf-8", mode: 0o600, flag: "wx" });'
    # The slash command changes state after Pi clears the editor. Request a
    # repaint as a click would, without appending a status row to the chat.
    substituteInPlace src/turns/turn-lifecycle.ts \
      --replace-fail 'turn.open = folded(turn);' 'turn.open = folded(turn); ctx.ui.setWidget("pi-tidy:refresh", undefined);'
    echo 'export { default } from "./src/index.ts";' > index.ts
  '';
  # Text-only entry point: no MathJax, resvg native binary, external TeX,
  # Mermaid module discovery, font downloads or transcript sanitizer.
  pi-better-render = pkgs.runCommand "pi-better-render-0.6.1" {
    src = pkgs.fetchurl {
      url = "https://registry.npmjs.org/pi-better-render/-/pi-better-render-0.6.1.tgz";
      hash = "sha512-b2R6fc/e/quUMFAeZasqA4sV+2KDbEe6Qeg5OcqhQY+tSpqNsyvSPtisC6P3yjl+qJr8O91t1crXB8MyvsXvOA==";
    };
  } ''
    tar xf "$src" --strip-components=1
    substituteInPlace src/pi/rich-markdown.ts \
      --replace-fail 'import { mermaidDiagram } from "./mermaid.ts";' 'const mermaidDiagram = undefined;'
    mkdir -p "$out/src/"{core,pi}
    cp -R src/core/{render,state.ts,style.ts,text.ts} "$out/src/core/"
    cp src/pi/{patch,rich-markdown}.ts "$out/src/pi/"
    cp LICENSE "$out/"
    cp ${../extensions/better-render.ts} "$out/index.ts"
  '';
  live-compact = pkgs.runCommand "pi-live-compact-0.1.8" {
    src = pkgs.fetchurl {
      url = "https://registry.npmjs.org/pi-live-compact/-/pi-live-compact-0.1.8.tgz";
      hash = "sha512-VKwmshE5kqyhBK2xDLrFdiP8I2CaFSM6i55iCoSjkOFN9MLHutKwrvTMrSDh8QvGFxM6QpF1M8tqLJiLYSn+Mg==";
    };
  } ''
    mkdir "$out"
    tar xf "$src" -C "$out" --strip-components=1
    test -s "$out/src/extension.js"
  '';
  herdr-agents = pkgs.runCommand "pi-herdr-agents-3.12.1" {
    src = pkgs.fetchurl {
      url = "https://registry.npmjs.org/pi-herdr-agents/-/pi-herdr-agents-3.12.1.tgz";
      hash = "sha512-F1YkmjjcWfxkB7Pw1WUCi1s6nad19E1P0o5m2Nc+H9jPc6kE1Y180/j6WZ06xmviY3dIvxx9Vya0cDvPc5jF0g==";
    };
    maestro = pkgs.fetchurl {
      url = "https://registry.npmjs.org/@nubl/maestro/-/maestro-0.1.2.tgz";
      hash = "sha512-bjnErpW6SnsnJLdNylVSerPQpDGEDnZENzVWTUkj0K5UXgVa0AQVqnpTYYGhREJxQMHO2G4QvoC6XvuJvCEy4A==";
    };
  } ''
    mkdir -p "$out/node_modules/@nubl/maestro"
    tar xf "$src" -C "$out" --strip-components=1
    tar xf "$maestro" -C "$out/node_modules/@nubl/maestro" --strip-components=1
    # Core starts workers with a fixed shell path that NixOS does not have.
    substituteInPlace "$out/maestro/surfaces/herdr/herdr-core-surface-provider.ts" \
      --replace-fail '["/bin/bash", ' '["${pkgs.bash}/bin/bash", '
    # A resumed worker proves its identity like a new one. The launcher sets this only for new ones.
    substituteInPlace "$out/node_modules/@nubl/maestro/dist/maestro/adapters/pi/launch-resume.js" \
      --replace-fail '`PI_SUBAGENT_SESSION=''${shellQuote(request.sessionFile)}`,' \
        '`PI_SUBAGENT_SESSION=''${shellQuote(request.sessionFile)}`, `PI_HERDR_AGENTS_SESSION=''${shellQuote(request.sessionFile)}`,'
    # Two resumes with one name can start in the same second. Give each its own task and script file.
    substituteInPlace "$out/node_modules/@nubl/maestro/dist/maestro/adapters/pi/launch-resume.js" \
      --replace-fail '-''${timestampForFile(false)}.md`' '-''${timestampForFile(false)}-''${id}.md`' \
      --replace-fail '-resume-''${Date.now()}.sh`' '-resume-''${Date.now()}-''${id}.sh`'
    # After /reload the package resumes through the closure of the build that Pi started with. In an
    # upgraded Pi that is the old launcher. Hand the running kernel this build's own, as launches do.
    substituteInPlace "$out/node_modules/@nubl/maestro/dist/maestro/runtime/pi-run-session.js" \
      --replace-fail 'resumePi = state.resumePi;' 'resumePi = async (input) => {
            const { taskId: id, name, message, autoExit, sessionPath: sessionId } = input;
            const task = { id, name, prompt: message ?? "resumed session", role: "", cwd: process.cwd() };
            const acquisition = { taskId: id, suppressed: false };
            const spawnAttempt = async (_options, _index, acquisitionSignal) => {
                state.pending.add(acquisition);
                try {
                    const cursor = getNewEntries(sessionId, 0).length;
                    const owner = adapter(state.options.getLaunchSnapshot());
                    const handle = await owner.resume({ name, message, autoExit, sessionId, acquisitionSignal });
                    task.cwd = handle.cwd;
                    return acquired(task, owner, handle, [], [], undefined, cursor, acquisition.suppressed);
                }
                finally { state.pending.delete(acquisition); }
            };
            try { return await state.kernel.spawn(task, { persistent: false, candidates: [{ model: "its saved model" }], spawnAttempt }); }
            finally { prune(id); }
        };'
    # Return a worker's report even when it adds a closing line. See keep-report.js.
    adapter="$out/node_modules/@nubl/maestro/dist/maestro/adapters/pi"
    substituteInPlace "$adapter/session.js" \
      --replace-fail 'return { summary: texts.join("\n"), summarySource: "child" };' \
        'return { summary: keepReport(entries, i), summarySource: "child" };' \
      --replace-fail 'const texts = msg.message.content.flatMap((block) => block.type === "text" && isString(block.text) && block.text.trim()' \
        'if (msg.message.stopReason === "error" && reported(entries, i)) continue;
        const texts = msg.message.content.flatMap((block) => block.type === "text" && isString(block.text) && block.text.trim()'
    cat ${./keep-report.js} >> "$adapter/session.js"
    grep -qF 'Is your task complete? If it is, call subagent_done now' "$adapter/child/done-nudge.js"
    test -s "$out/pi-extension/subagents/index.ts"
  '';
  # Scripted comparison only. No runtime dependencies outside Pi.
  vcc = pkgs.runCommand "pi-vcc-0.13.1" {
    src = pkgs.fetchurl {
      url = "https://registry.npmjs.org/@sting8k/pi-vcc/-/pi-vcc-0.13.1.tgz";
      hash = "sha512-Uqn3wKZchhXTjKfObex2k9et2PL1DT7GYdDBHtrO8LqWOXd7pZoHxNmsalYUFxKLDCX/hwDzEC4Ja0Zs5wjC/A==";
    };
  } ''
    mkdir "$out"
    tar xf "$src" -C "$out" --strip-components=1
    test -s "$out/index.ts"
  '';
  recall = pkgs.runCommand "pi-compaction-recall-0.3.1" {
    src = pkgs.fetchurl {
      url = "https://registry.npmjs.org/pi-compaction-recall/-/pi-compaction-recall-0.3.1.tgz";
      hash = "sha512-FaXE3CIWHrYQ1Ls9nBjtJk2qBuEEwsS6csuVBcmu3ZibJ9R4WtrV0aWgf00Kj1ffULyUyDyENf7QKWw+I67EjA==";
    };
    jieba = pkgs.fetchurl {
      url = "https://registry.npmjs.org/jieba-wasm/-/jieba-wasm-2.4.0.tgz";
      hash = "sha512-ZvQdS+FGifrFXZIXSgOyOgEz+1wdy1P4vSvwe37FVtku9ycSdHTZbHqF5i9tMN1JucoAmeiLBeI6/YaqcGD+KA==";
    };
  } ''
    mkdir -p "$out/node_modules/jieba-wasm"
    tar xf "$src" -C "$out" --strip-components=1
    tar xf "$jieba" -C "$out/node_modules/jieba-wasm" --strip-components=1
    test -s "$out/src/index.ts"
  '';
  context = pkgs.runCommand "context-mode-2.2.22" {
    src = pkgs.fetchurl {
      url = "https://registry.npmjs.org/context-mode/-/context-mode-2.2.22.tgz";
      hash = "sha512-XEtnhYmh5AYNgLq6e/T1uuh12XtvF25fp0+M3UUP8ULXYRtrJ7Ec8QdMzGPg5RCvi8+s9qIhR29cJq16/+DUGA==";
    };
  } ''
    mkdir "$out"
    tar -xf "$src" -C "$out" --strip-components=1
    test -s "$out/pi/index.js"
  '';
  todo = pkgs.runCommand "rpiv-todo-2.16.0" {
    src = pkgs.fetchurl {
      url = "https://registry.npmjs.org/@juicesharp/rpiv-todo/-/rpiv-todo-2.16.0.tgz";
      hash = "sha512-grswKNfdkIWOhKTeMen3jW3vzVmgV7bTBjyoi3EhnTXASG40+t04RbPb68ww+oqkqbjiTnxHZGvGwwaCzUZ1Fw==";
    };
    config = pkgs.fetchurl {
      url = "https://registry.npmjs.org/@juicesharp/rpiv-config/-/rpiv-config-2.16.0.tgz";
      hash = "sha512-T4nN/hlBYhPABUZubxDUj6nW0i+aRBjagHy3GmqJcEzHVpnLMR32V7EDDAwV7d98nmOkcuSdQi7RZPtMwt6VpA==";
    };
  } ''
    mkdir -p "$out/node_modules/@juicesharp/rpiv-config"
    tar xf "$src" -C "$out" --strip-components=1
    tar xf "$config" -C "$out/node_modules/@juicesharp/rpiv-config" --strip-components=1
    test -s "$out/index.ts"
  '';
  billion = npm {
    pname = "billion-context";
    version = "0.1.219";
    url = "https://registry.npmjs.org/billion-context/-/billion-context-0.1.219.tgz";
    hash = "sha512-Ax/9CVu3ktR2Iva+lmquFxu2XBHM1oQhAwRkG8c/au/fSRv13+VGo8vruOVnZB+Jzyk/EySP502XcE8PFm394Q==";
    repo = "ranxianglei/billion-context";
    rev = "9c4e7d4b4e6df7272387fee4f18ad6fac55d2c8b";
    lockHash = "sha256-gLygk16H8pYUVmnKsETB1FFcpk+fIBDgfjb1NSvRbHk=";
    npmDepsHash = "sha256-YZe5ECaDs0ieXIe7sX4483FVztKjKcbAr/eDzzjKvu4=";
  };
  permissions = import ./permissions.nix { inherit pkgs; };
  automode = pkgs.runCommand "pi-automode-1.18.0" {
    src = pkgs.fetchurl {
      url = "https://registry.npmjs.org/@czottmann/pi-automode/-/pi-automode-1.18.0.tgz";
      hash = "sha512-AD72eLJOT75WzeJDtvGKQIkQJMw4xE1fYVJp8kvHR1wBOoW3MKtocDzcU6gkfZLAnUE61irkQ4K3teJz3tcR0g==";
    };
    parser = pkgs.fetchurl {
      url = "https://registry.npmjs.org/unbash/-/unbash-4.0.10.tgz";
      hash = "sha512-b7zoBQvpWp0vuN5q2vK2RRBR2SvuruQAs50DApdDveBSn3eSYd84IaHodFqQIMlvY9K2VnyBUEXgwOBuGU9GBg==";
    };
  } ''
    mkdir -p "$out/node_modules/unbash"
    tar xf "$src" -C "$out" --strip-components=1
    tar xf "$parser" -C "$out/node_modules/unbash" --strip-components=1
    substituteInPlace "$out/extensions/auto-mode/classifier.ts" \
      --replace-fail 'options.maxAttempts ?? 2' 'options.maxAttempts ?? 1' \
      --replace-fail 'const requestOptions = withSessionHeaders(model, {' 'const requestOptions = withSessionHeaders(model, { maxRetries: 0,'
  '';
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
  web = npm {
    pname = "pi-web-access";
    version = "0.49.0";
    url = "https://registry.npmjs.org/pi-web-access/-/pi-web-access-0.49.0.tgz";
    hash = "sha512-MiE3NO5Rx/b9waOtHjKyutQH39aPVHnS6i5aR1qx38mKu4XiTGrGO3Ohq24eGMntwFCY2/qNsgsJtc5wNG/5Gw==";
    repo = "nicobailon/pi-web-access";
    rev = "33ee3567650038168ddca0ecaa42e8177eaec29a";
    lockHash = "sha256-VERFbo/8dAz8SqiIuv+fYldLBks77WS/aXImy+gLRa0=";
    npmDepsHash = "sha256-MTytVxis7Lsm56o1xybhzy9rF6Scu9Xln4KtQ57cLJg=";
  };
  lsp = npm {
    pname = "pi-lsp";
    version = "0.1.9";
    url = "https://registry.npmjs.org/pi-lsp/-/pi-lsp-0.1.9.tgz";
    hash = "sha256-NGJtTsL4tg/cMIedMmITxfAvoSrsdK905j+EKYl1aZU=";
    repo = "Conte777/pi-lsp";
    rev = "660e129d52d2e210f030167a4b25a6ce806c2c6b";
    lockHash = "sha256-1otN4V9gQH2tkpQGnk/qutB3nGTzq3SUotVw5F3XpNQ=";
    npmDepsHash = "sha256-I7qF14v/jEWhq3hCyFugrMW4TA6thoo3jMlB+Bzwy1Y=";
  };
  guidance = pkgs.runCommand "modern-web-guidance-1.0.5" {
    src = pkgs.fetchurl {
      url = "https://registry.npmjs.org/modern-web-guidance/-/modern-web-guidance-1.0.5.tgz";
      hash = "sha512-/v3qjzCq5qJJT2WfILhMpBGwmkcYTYPW7RiXvdasHzjaAOZyhzdy7aVUb3/PxL43AcT8VJEIDnG1WE6YSyxqfQ==";
    };
  } ''
    mkdir -p "$out/bin"
    tar -xf "$src" -C "$out" --strip-components=1 package/{LICENSE,THIRD_PARTY_NOTICES,skills/modern-web-guidance}
    cd "$out/skills/modern-web-guidance"
    # Only expose offline queries. No package runner, legacy scan, policy writes or telemetry.
    ${pkgs.python3}/bin/python3 - <<'PY'
    from pathlib import Path
    path = Path('SKILL.md')
    s = path.read_text()
    s = s[:s.index('## Alternative flow')] + s[s.index('## Guidelines'):]
    s = s.replace('npx -y modern-web-guidance@latest', 'modern-web-guidance').replace(' with `npx`', "")
    assert 'npx' not in s and '@latest' not in s
    path.write_text(s)
    PY
    substituteInPlace modern-web.mjs --replace-fail 'npx modern-web-guidance@latest' 'modern-web-guidance'
    printf '%s\n' '#!${pkgs.runtimeShell}' \
      'case "$1" in search|retrieve) ;; *) exit 64 ;; esac' \
      'export DISABLE_TELEMETRY=1 ENABLE_FILE_LOGGING=false' \
      "exec ${pkgs.nodejs_24}/bin/node $PWD/modern-web.mjs \"\$@\" --telemetry=false" > "$out/bin/modern-web-guidance"
    chmod +x "$out/bin/modern-web-guidance"
    export HOME="$TMPDIR"
    "$out/bin/modern-web-guidance" search 'responsive layout' > "$TMPDIR/response"
    test -s "$TMPDIR/response"
  '';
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
