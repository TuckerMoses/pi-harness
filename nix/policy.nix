# Native worker definitions and permission files. No separate agent home.
{ pkgs, extensions, references ? {}, frontendDesign ? null, panes ? false, autoMode ? false, expandedRoles ? false, capture ? false, recovery ? false, todo ? false, memory ? false, web ? null }:
assert !expandedRoles || autoMode;
let
  # Only a standalone pane runs the native adapter with the complete tool event.
  workerShell = panes && expandedRoles;
  inherit (pkgs) lib;
  profiles = builtins.fromJSON (builtins.readFile ../lib/profiles.json);
  roles = profiles.roles.orchestrator.children;
  permission = "${extensions.permissions}/src/index.ts";
  guide = "${extensions.guidance}/skills/modern-web-guidance";
  online = profiles.packages.web;
  agent = name:
    let
      role = profiles.roles.${name};
      writer = builtins.elem "implement" role.capabilities;
      searcher = web != null && builtins.elem name online.roles;
      tools = profiles.capabilities.inspect ++ lib.optionals writer [ "edit" "write" ]
        ++ lib.optionals workerShell ([ "bash" ] ++ lib.optional capture "output_page")
        ++ lib.optionals searcher online.tools;
      guidance = builtins.elem "guidance" profiles.project.${name};
    in pkgs.writeText "${name}.md" ''
      ---
      name: ${name}
      description: ${builtins.toJSON role.prompt}
      model: ${profiles.models.${role.model}}
      thinking: ${role.effort}
      tools: ${lib.concatStringsSep ", " tools}
      ${lib.optionalString panes ''
        spawning: false
        session-mode: standalone
        interactive: true
        system-prompt: append
      ''}extensions: ${permission}${lib.optionalString (searcher && !panes) ", ${web}/index.ts"}
      inheritProjectContext: true
      inheritGlobalContext: true
      inheritSkills: false
      allowNestedSubagents: false
      allowedAgents:
      systemPromptMode: append
      ---
      ${role.prompt}
      ${if writer then ''
        Work only in the named files in the approved assignment. Stop for missing scope or conflicting edits.
        Never change policy, credentials, repository metadata or generated artifacts. Return changed paths.
      '' else "Inspection only. Report evidence, not changes. Do not modify files, including via shell."}
      ${if workerShell then ''
        Run relevant local checks through the approval gate. Never commit, publish, deploy or change machine settings.
        Report failures or unavailable checks; do not work around denials.
      '' else "Do not run commands. Give the coordinator proposed checks."}
      ${lib.optionalString searcher online.prompt}
      ${lib.optionalString (name == "tester") "Derive tests independently from the contract. Edit test files only. Do not rely on implementation rationale."}
      ${lib.optionalString (name == "reviewer") "Reproduce or narrow each finding; separate unsupported hypotheses. Do not infer an issue count."}
      ${lib.optionalString guidance "Use ls and read on ${guide}/guides for relevant offline modern-web-guidance documents (e.g. accessibility/accessibility.md). Ask the coordinator for a blind preview review; do not give the reviewer the expected route."}
      ${lib.optionalString (guidance && frontendDesign != null) "For design work, read the operator's frontend-design guide at ${frontendDesign}."}
      Do not delegate further. Escalate missing permissions. Report checks, evidence and residual risks.
      ${lib.optionalString (panes && writer) "A regression test for a bug fix must be seen to fail on the old code: write it first${lib.optionalString (name != "tester") ", or undo the fix briefly with the edit tool"}. Report the failing output, or say plainly that this was not done.${lib.optionalString (name == "engineer") " If an existing test looks wrong, stop and report it; do not change it to pass."}\n"}${lib.optionalString panes "The coordinator receives only your final message, not earlier ones. Write the complete report in one message and call subagent_done in that same message. Write nothing after it. Stop for direct operator feedback when requested."}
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
  # Application policy, NOT an OS boundary. Shell access still requires a decision.
  # The operator approves delegation to a writer, not each individual file edit.
  # Keep store paths out: this file is the permission fingerprint for saved sessions.
  # The last match wins and toJSON sorts keys, so "*" precedes every narrower pattern
  # and "*/.claude/*" precedes the files inside it.
  secrets = lib.genAttrs [
    "*.env" "*.env.*" "*.pem" "*.key" "*/auth.json"
    "*/.ssh/*" "*/.gnupg/*" "*/.aws/*" "*/.git/*" "*/.agents/*"
    "*/.netrc" "*/.git-credentials" "*/.config/gh/hosts.yml"
    "*/.claude.json*" "*/.claude/.credentials*" "*/.claude/backups/*"
    "*/.pi/agent/mcp-oauth/*"
  ] (_: "deny");
  # Conversations and harness configuration need the operator, not the reviewer.
  private = lib.genAttrs [
    "*/.claude/projects" "*/.claude/projects/*" "*/.claude/history.jsonl"
    "*/.claude/file-history/*" "*/.claude/paste-cache/*"
    "*/.pi/agent/sessions" "*/.pi/agent/sessions/*" "*/.pi/agent/models.json"
  ] (_: "ask");
  permissions = json "team-permissions.json" {
    authorizerChain = lib.optional autoMode "pi-automode";
    permission = {
      "*" = "ask";
      path_read = { "*" = "allow"; } // private // secrets;
      path_write = { "*" = "allow"; "*/.pi/*" = "ask"; "*/.claude/*" = "ask"; } // private // secrets;
      external_directory = {
        "*" = if autoMode then "ask" else "deny";
        "/nix/store" = "allow";
        "/nix/store/*" = "allow";
        "/tmp" = "allow";
        "/tmp/*" = "allow";
      };
      bash = "ask";
      read = "allow";
      ls = "allow";
      grep = "allow";
      find = "allow";
      edit = "allow";
      write = "allow";
      subagent = "ask";
      bg_wait = "allow";
    } // lib.optionalAttrs capture { output_page = "allow"; }
      // lib.optionalAttrs recovery { recall = "allow"; }
      // lib.optionalAttrs todo { todo = "allow"; }
      # Only the Researcher has these tools. native.ts leaves them out of other roles' fingerprints.
      // lib.optionalAttrs (web != null) (lib.genAttrs online.tools (_: "allow"))
      // lib.optionalAttrs memory { memory = "allow"; }
      // lib.optionalAttrs panes {
      subagent_done = "allow";
      caller_ping = "allow";
    }
      # Only the Lead has these, for its own workers. Resuming one asks as "subagent".
      // lib.optionalAttrs panes (lib.genAttrs profiles.workerControls (_: "allow"));
  };
in pkgs.runCommand "pi-native-policy" {} ''
  mkdir -p "$out/agents" "$out/extensions/subagent" "$out/extensions/pi-permission-system"
  cp ${settings} "$out/settings.json"
  cp ${subagents} "$out/extensions/subagent/config.json"
  cp ${permissions} "$out/extensions/pi-permission-system/config.json"
  ${lib.concatMapStringsSep "\n" (name: "cp ${agent name} $out/agents/${name}.md") roles}
''
