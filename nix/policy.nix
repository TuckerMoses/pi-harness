# Native worker definitions and permission files. No separate agent home.
{ pkgs, extensions, references ? {}, frontendDesign ? null, panes ? false, autoMode ? false, expandedRoles ? false, capture ? false, recovery ? false, todo ? false }:
assert !expandedRoles || autoMode;
let
  # Only a standalone pane runs the native adapter with the complete tool event.
  workerShell = panes && expandedRoles;
  inherit (pkgs) lib;
  profiles = builtins.fromJSON (builtins.readFile ../lib/profiles.json);
  roles = profiles.roles.orchestrator.children;
  permission = "${extensions.permissions}/src/index.ts";
  guide = "${extensions.guidance}/skills/modern-web-guidance";
  # Attribute names cannot carry store context. The Frontend definition retains the reference.
  guideKey = builtins.unsafeDiscardStringContext guide;
  documents = builtins.attrValues references ++ lib.optional (frontendDesign != null) frontendDesign;
  readable = lib.genAttrs (map (file: builtins.unsafeDiscardStringContext "${file}") documents) (_: "allow");
  agent = name:
    let
      role = profiles.roles.${name};
      writer = builtins.elem "implement" role.capabilities;
      tools = profiles.capabilities.inspect ++ lib.optionals writer [ "edit" "write" ] ++ lib.optional workerShell "bash";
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
      ''}extensions: ${permission}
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
      ${lib.optionalString (name == "tester") "Derive tests independently from the contract. Edit test files only. Do not rely on implementation rationale."}
      ${lib.optionalString (name == "reviewer") "Reproduce or narrow each finding; separate unsupported hypotheses. Do not infer an issue count."}
      ${lib.optionalString guidance "Use ls and read on ${guide}/guides for relevant offline modern-web-guidance documents (e.g. accessibility/accessibility.md). Ask the coordinator for a blind preview review; do not give the reviewer the expected route."}
      ${lib.optionalString (guidance && frontendDesign != null) "For design work, read the operator's frontend-design guide at ${frontendDesign}."}
      Do not delegate further. Escalate missing permissions. Report checks, evidence and residual risks.
      ${lib.optionalString panes "Write the final report as assistant text BEFORE invoking subagent_done. A bare completion call can send an empty result. Stop for direct operator feedback when requested."}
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
  permissions = json "team-permissions.json" {
    authorizerChain = lib.optional autoMode "pi-automode";
    permission = {
      "*" = "ask";
      path = {
        "*" = "allow";
        "*.env" = "deny";
        "*.env.*" = "deny";
        "*.pem" = "deny";
        "*.key" = "deny";
        "*/auth.json" = "deny";
        "*/.ssh/*" = "deny";
        "*/.gnupg/*" = "deny";
        "*/.aws/*" = "deny";
        "*/.git/*" = "deny";
        "*/.pi/*" = "deny";
        "*/.claude/*" = "deny";
        "*/.agents/*" = "deny";
      };
      external_directory = "deny";
      external_directory_read = { "*" = "deny"; } // readable // {
        "${guideKey}/SKILL.md" = "allow";
        "${guideKey}/guides" = "allow";
        "${guideKey}/guides/*" = "allow";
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
      // lib.optionalAttrs panes {
      subagent_done = "allow";
      caller_ping = "allow";
    };
  };
in pkgs.runCommand "pi-native-policy" {} ''
  mkdir -p "$out/agents" "$out/extensions/subagent" "$out/extensions/pi-permission-system"
  cp ${settings} "$out/settings.json"
  cp ${subagents} "$out/extensions/subagent/config.json"
  cp ${permissions} "$out/extensions/pi-permission-system/config.json"
  ${lib.concatMapStringsSep "\n" (name: "cp ${agent name} $out/agents/${name}.md") roles}
''
