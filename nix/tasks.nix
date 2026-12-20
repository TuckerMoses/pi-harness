{ pkgs }:
let
  job = builtins.fromJSON (builtins.readFile ../benchmarks/smoke.json);
  task = name: instruction: oracle: verifier:
    let
      pin = builtins.head (builtins.filter (t: t.path == name) job.tasks);
      source = path: hash: pkgs.fetchurl {
        inherit hash;
        url = "https://raw.githubusercontent.com/open-thoughts/OpenThoughts-TBLite/${pin.git_commit_id}/${name}/${path}";
      };
    in {
      revision = pin.git_commit_id;
      instruction = source "instruction.md" instruction;
      oracle = source "solution/solve.sh" oracle;
      verifier = source "tests/test_outputs.py" verifier;
    } // pkgs.lib.optionalAttrs (name == "jsonl-aggregator") {
      inputs = pkgs.runCommand "jsonl-aggregator-inputs" {} ''
        mkdir "$out"
        cd "$out"
        ${pkgs.python313}/bin/python3 ${source "environment/task-deps/generate_records.py" "sha256-H0l6ebrfQ0cnS141D2bbV38TNahfOjepG5BgUtaQfIQ="}
      '';
    };
in {
  jsonl-aggregator = task "jsonl-aggregator"
    "sha256-gpbQU1Dn6jDgqMduHmkP6owWQpgbotQBf0jNMqFAyAE="
    "sha256-mKRQ+uR3pgLnR7+hok+DLJ7VxlPiQd5Ib53ZzTHc4bg="
    "sha256-nLHHt5M6HyxSa5FL5ODwEex8xa/aeJbZ8VJTueUj2/M=";
  monorepo-changelog-cli = task "monorepo-changelog-cli"
    "sha256-vE/saakpgotTpo0u8V4EsfPdd5NsyBWa7m5eND2Wxks="
    "sha256-6BGQjeffWG6x5PkzqJ14YlYQmWQCgV5rGDQg3GjtX/I="
    "sha256-86JC6WdflMyRwIT8mql6pgtOUydBHqKRjIOPV+g9Wi4=";
}
