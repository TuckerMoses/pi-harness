{ pkgs }:
let
  job = builtins.fromJSON (builtins.readFile ../benchmarks/smoke.json);
  task = builtins.head (builtins.filter (t: t.path == "jsonl-aggregator") job.tasks);
  source = path: hash: pkgs.fetchurl {
    inherit hash;
    url = "https://raw.githubusercontent.com/open-thoughts/OpenThoughts-TBLite/${task.git_commit_id}/${task.path}/${path}";
  };
  generate = source "environment/task-deps/generate_records.py" "sha256-H0l6ebrfQ0cnS141D2bbV38TNahfOjepG5BgUtaQfIQ=";
in {
  revision = task.git_commit_id;
  instruction = source "instruction.md" "sha256-gpbQU1Dn6jDgqMduHmkP6owWQpgbotQBf0jNMqFAyAE=";
  oracle = source "solution/solve.sh" "sha256-mKRQ+uR3pgLnR7+hok+DLJ7VxlPiQd5Ib53ZzTHc4bg=";
  verifier = source "tests/test_outputs.py" "sha256-nLHHt5M6HyxSa5FL5ODwEex8xa/aeJbZ8VJTueUj2/M=";
  inputs = pkgs.runCommand "jsonl-aggregator-inputs" {} ''
    mkdir "$out"
    cd "$out"
    ${pkgs.python313}/bin/python3 ${generate}
  '';
}
