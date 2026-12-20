{ pkgs, pi, extensions, bench }:
let
  rev = "6ab2d5e818ab60863d53676f159491edee03687e";
  src = pkgs.fetchurl {
    url = "https://codeload.github.com/compactbench/compactbench/tar.gz/${rev}";
    hash = "sha256-eXcqjyFnIeAYxtizPbeOp72p5EuoDG2WZLakCjaZiy4=";
  };
  encodingUrl = "https://openaipublic.blob.core.windows.net/encodings/cl100k_base.tiktoken";
  encoding = pkgs.fetchurl {
    url = encodingUrl;
    hash = "sha256-Ijkht27pm96ZW3/3OFE+7xAPtR0YyTWXoRO8/+hlsqc=";
  };
  cb = pkgs.runCommand "compactbench-public-${rev}" {} ''
    mkdir -p "$out/encoding"
    tar -xzf ${src} -C "$out" --strip-components=1
    ln -s ${encoding} "$out/encoding/${builtins.hashString "sha1" encodingUrl}"
  '';
  python = pkgs.python3.withPackages (p: [ p.pydantic p.pydantic-settings p.tiktoken ]);
in pkgs.writeShellScriptBin "context-lab" ''
  export PI_HARNESS_RUNTIME=${bench.runtime} PYTHONPATH=${../lib}:${cb}/src TIKTOKEN_CACHE_DIR=${cb}/encoding
  export CB_REV=${rev} TODO_SOURCE=${../extensions/todo-compact.ts}
  export LIVE_COMPACT=${extensions.live-compact}/src/extension.js BILLION=${extensions.billion}/dist/agent/billion-context.js
  if [ "''${1:-}" = --general ] || [ "''${1:-}" = --baseline ]; then
    export CONTEXT_SOURCE=${extensions.context}/pi/index.js RECALL_SOURCE=${extensions.recall}/src/index.ts
    export TEST_PYTEST=${pkgs.python3Packages.pytest}/bin/pytest TEST_NODE=${pkgs.nodejs_24}/bin/node
    export TEST_CC=${pkgs.stdenv.cc}/bin/cc TEST_GIT=${pkgs.gitMinimal}/bin/git
    if [ "$1" = --baseline ]; then
      [ "$#" = 1 ] || { echo 'The scripted baseline takes no other arguments.' >&2; exit 2; }
      export RECOVERY_SOURCE=${../extensions/recovery.ts} CAPTURE_SOURCE=${../extensions/capture.ts}
      export VCC_SOURCE=${extensions.vcc}/index.ts
      exec ${python}/bin/python3 -Bs ${../benchmarks}/baseline.py
    fi
    shift
    exec ${python}/bin/python3 -Bs ${../benchmarks}/general.py "$@"
  fi
  if [ "''${1:-}" = --triage ] || [ "''${1:-}" = --recall ]; then
    [ "$#" = 1 ] || { echo 'These scripted checks take no other arguments.' >&2; exit 2; }
    export RECALL_SOURCE=${extensions.recall}/src/index.ts CONTEXT_SOURCE=${extensions.context}/pi/index.js
    export TEST_PYTEST=${pkgs.python3Packages.pytest}/bin/pytest
    exec ${python}/bin/python3 -Bs ${../benchmarks}/retrieval.py "$1"
  fi
  if [ "''${1:-}" = --retention ]; then
    [ "$#" = 1 ] || { echo 'The scripted retention rehearsal takes no other arguments.' >&2; exit 2; }
    export RECOVERY_SOURCE=${../extensions/recovery.ts} PYTHONPATH=${../benchmarks}:$PYTHONPATH
    exec ${python}/bin/python3 -Bs ${../benchmarks/retention.py}
  fi
  exec ${python}/bin/python3 -Bs ${../benchmarks/context.py} "$@"
''
