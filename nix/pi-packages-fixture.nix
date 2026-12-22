# A local package for the tests, built as a real one is: every kind of content, a dependency,
# and an install script that would fail the build if it ran.
{ pkgs, pi, extensions }:
let
  pack = name: files: pkgs.runCommand "${name}.tgz" {} (''
    mkdir package
  '' + pkgs.lib.concatStrings (pkgs.lib.mapAttrsToList (path: text: ''
    mkdir -p "package/$(dirname ${path})"
    cp ${pkgs.writeText "fixture" text} package/${path}
  '') files) + ''
    tar czf "$out" package
  '');
  tools = {
    name = "@fixture/tools";
    version = "1.0.0";
    type = "module";
    scripts.postinstall = "exit 1";
    dependencies.fixture-dep = "^2.0.0";
    peerDependencies."@earendil-works/pi-coding-agent" = "*";
  };
  sources = {
    "node_modules/@fixture/tools" = pack "fixture-tools" {
      "package.json" = builtins.toJSON (tools // {
        pi = { extensions = [ "./src/*.ts" ]; skills = [ "./skills" ]; prompts = [ "./prompts" ]; themes = [ "./themes/*.json" ]; };
      });
      "src/index.ts" = ''
        import { Type } from "typebox";
        import { answer } from "fixture-dep";
        const tool = (name: string) => ({ name, label: name, description: "Fixture", parameters: Type.Object({}),
          execute: async () => ({ content: [{ type: "text" as const, text: answer }], details: {} }) });
        export default function (pi: any) {
          pi.registerTool(tool("fixture_note"));
          pi.on("session_start", async () => { pi.registerTool(tool("fixture_late")); });
        }
      '';
      "skills/fixture-skill/SKILL.md" = "---\nname: fixture-skill\ndescription: FIXTURE_SKILL\n---\nBody\n";
      "prompts/fixture-prompt.md" = "FIXTURE_PROMPT $1\n";
      "themes/fixture.json" = builtins.toJSON { name = "fixture"; };
    };
    "node_modules/fixture-dep" = pack "fixture-dep" {
      "package.json" = builtins.toJSON { name = "fixture-dep"; version = "2.1.0"; type = "module"; main = "index.js"; };
      "index.js" = "export const answer = 'FIXTURE_ANSWER';\n";
    };
  };
in import ./packages.nix {
  inherit pkgs pi extensions sources;
  locks = [ rec {
    package = { name = "pi-package"; version = "1.0.0"; private = true; dependencies."@fixture/tools" = "1.0.0"; };
    packageLock = {
      inherit (package) name version;
      lockfileVersion = 3;
      requires = true;
      packages = {
        "" = package;
        "node_modules/@fixture/tools" = {
          inherit (tools) version dependencies peerDependencies;
          resolved = "https://fixture.invalid/tools.tgz";
          hasInstallScript = true;
        };
        "node_modules/fixture-dep" = { version = "2.1.0"; resolved = "https://fixture.invalid/dep.tgz"; };
      };
    };
  } ];
}
