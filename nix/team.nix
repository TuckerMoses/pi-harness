# Generate a separate agent directory from the same role registry as the CLI.
# No symlinks to stock provider logins. Only explicitly trusted interactive work.
{ pkgs, extensions }:
let
  inherit (pkgs) lib;
  profiles = builtins.fromJSON (builtins.readFile ../pih/profiles.json);
  roles = profiles.roles.orchestrator.children;
  permission = "${extensions.permissions}/src/index.ts";
  agent = name:
    let
      role = profiles.roles.${name};
      tools = profiles.capabilities.inspect;
    in pkgs.writeText "${name}.md" ''
      ---
      name: ${name}
      description: ${builtins.toJSON role.prompt}
      model: ${profiles.models.${role.model}}
      thinking: ${role.effort}
      tools: ${lib.concatStringsSep ", " tools}
      extensions: ${permission}
      inheritProjectContext: true
      inheritGlobalContext: true
      inheritSkills: false
      allowNestedSubagents: false
      allowedAgents:
      systemPromptMode: append
      ---
      ${role.prompt}
      This is a read-only planning pilot. Return a proposed change instead of making edits.
      Do not delegate further. Escalate missing permissions. Report checks, evidence and residual risks.
    '';
  json = name: value: pkgs.writeText name (builtins.toJSON value);
  settings = json "team-settings.json" {
    subagents = { disableBuiltins = true; defaultInheritGlobalContext = true; };
    defaultProjectTrust = "never";
    cacheWarming = "off";
    retry.enabled = false;
    enableAnalytics = false;
  };
  subagents = json "subagent-config.json" {
    toolActivation = "eager";
    defaultSubagentContext = "fresh";
    scheduledRuns.enabled = false;
    missions.enabled = false;
    intercomBridge.mode = "off";
    asyncByDefault = true;
    maxSubagentDepth = 1;
    maxSubagentSpawnsPerSession = 8;
    maxSubagentSpawnsPerRun = 4;
    globalConcurrencyLimit = 2;
    maxActiveAsyncRunsPerSession = 2;
    timeoutMs = 600000;
    toolTimeoutMs = 90000;
    disabledFeatures = [ "agent-management" "external-machines" "session-sharing" "workflow-scripts" "spawn-budget-grants" "control-overrides" ];
    authorityPolicy = {
      projectOpen = "forbid";
      inspectorOpen = "forbid";
      scheduleCreate = "forbid";
      spawnBudgetGrant = "forbid";
      discardWorktree = "forbid";
      destructiveCleanup = "forbid";
    };
  };
  # A permission policy, NOT an OS boundary. Disable shell for this first team.
  permissions = json "team-permissions.json" {
    permission = {
      "*" = "ask";
      path = {
        "*" = "allow";
        "*.env" = "deny";
        "*.env.*" = "deny";
        "*.pem" = "deny";
        "*.key" = "deny";
        "*/auth.json" = "deny";
      };
      external_directory = "deny";
      bash = "deny";
      read = "allow";
      ls = "allow";
      grep = "allow";
      find = "allow";
      edit = "ask";
      write = "ask";
      subagent = "ask";
      bg_wait = "allow";
    };
  };
in pkgs.runCommand "pi-team-profile" {} ''
  mkdir -p "$out/agents" "$out/extensions/subagent" "$out/extensions/pi-permission-system"
  cp ${settings} "$out/settings.json"
  cp ${subagents} "$out/extensions/subagent/config.json"
  cp ${permissions} "$out/extensions/pi-permission-system/config.json"
  ${lib.concatMapStringsSep "\n" (name: "cp ${agent name} $out/agents/${name}.md") roles}
''
