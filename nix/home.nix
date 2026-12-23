# No activation scripts, credential copies or replacement of Pi's writable settings.
{ runtime, preview }:
{ lib, config, ... }:
let
  cfg = config.programs.pi-harness;
  inherit (runtime) pkgs extensions;
  # Materialize only selected documents, not a read grant to their source tree.
  document = file: pkgs.runCommand "pi-reference.md" {} ''
    cp ${lib.escapeShellArg "${file}"} "$out"
  '';
  references = lib.mapAttrs (_: document) cfg.team.references;
  frontendDesign = if cfg.project.frontendDesign == null then null else document cfg.project.frontendDesign;
  panes = cfg.native.backend == "herdr";
  inherit (cfg.native) capture recovery todo memory autoMode expandedRoles;
  web = if cfg.native.web == null then null else import ./web.nix { inherit pkgs extensions; provider = cfg.native.web; };
  project = import ./policy.nix { inherit pkgs extensions references frontendDesign panes capture recovery todo memory autoMode expandedRoles web; };
  inherit (cfg.native) modelPreset reviewClaude;
  claudeEnabled = cfg.native.fable || modelPreset == "claude" || cfg.native.claude;
  bench = import ./runtime.nix (runtime // { inherit project frontendDesign panes modelPreset claudeEnabled; }
    // lib.optionalAttrs cfg.browser.enable { inherit preview; });
  native = import ./native.nix {
    inherit pkgs extensions panes capture recovery todo memory autoMode expandedRoles web;
    inherit (cfg.native) router reviewer;
    # Not part of the policy: it limits what an approved command reaches, not what is approved.
    sandbox = if cfg.native.sandbox.enable then cfg.native.sandbox else null;
    runtime = bench.nativeRuntime;
    bridge = if claudeEnabled then runtime.bridge else null;
    inherit reviewClaude;
    bench = if cfg.bench.enable || cfg.browser.enable || modelPreset == "claude" then bench else null;
  };
  autocompact = import ./autocompact.nix { inherit pkgs; };
  packages = import ./packages.nix {
    inherit pkgs;
    inherit (runtime) pi;
    inherit (cfg.packages) directory;
    # Every other extension Home Manager links, to check that Pi starts with all of them.
    extensions = lib.mapAttrs' (path: file: lib.nameValuePair (lib.removePrefix extensionDir path) "${file.source}")
      (lib.filterAttrs (path: file: lib.hasPrefix extensionDir path && path != extensionDir + "pi-packages" && file.enable)
        config.home.file);
    # Every tool the harness and its delegation packages register, whether or not it is on now:
    # roles, workers and permission rules know these by name only.
    reserved = lib.optionals cfg.native.enable [
      "web_search" "fetch_content" "recall" "output_page" "todo" "memory"
      "bg_wait" "caller_ping" "caller_notify" "contact_supervisor"
      "subagent" "subagent_done" "subagent_launch" "subagent_supervisor" "subagent_send" "subagent_stop"
      "subagent_interrupt" "subagent_cancel" "subagent_resume" "subagents_list" "subagents_write_task_models"
      "worktree_list" "worktree_remove"
    ];
  };
  path = lib.types.strMatching "(~/|/).+";
  program = lib.types.strMatching "[^[:space:]]+";
  strings = type: example: description: lib.mkOption {
    type = lib.types.listOf type;
    default = [];
    inherit example description;
  };
  extensionDir = ".pi/agent/extensions/";
  installed = packages.names != [];
  replaced = builtins.filter (name: builtins.elem name cfg.packages.managed) packages.names;
  referenceList = lib.optionalString (references != {}) (''

      Read these documents with the read tool when called for by the instructions above:
    '' + lib.concatStringsSep "\n" (lib.mapAttrsToList (key: file: "- ${key}: ${file}") references));
in {
  options.programs.pi-harness = {
    enable = lib.mkEnableOption "Pi harness configuration";
    bench.enable = lib.mkEnableOption "the standalone pi-bench evaluation and reporting tool";
    usagePolicy = lib.mkOption {
      type = lib.types.nullOr (lib.types.submodule {
        options = lib.genAttrs [ "notify" "review" "pause" "ceiling" ]
          (_: lib.mkOption { type = lib.types.ints.between 1 100; });
      });
      default = null;
      description = "Advisory Claude usage thresholds in percent. Does not enable inference.";
    };
    native.enable = lib.mkEnableOption "managed roles and automatic routing in ordinary Pi (requires reviewed settings)";
    native.fable = lib.mkEnableOption "legacy spelling of native.claude";
    native.claude = lib.mkEnableOption "selectable guarded Claude models (Max/Ultra with extra usage disabled)";
    native.modelPreset = lib.mkOption {
      type = lib.types.enum [ "openai" "claude" ];
      default = "openai";
      description = "Base role defaults. The mixed Claude preset includes /role benchmark and requires Herdr.";
    };
    native.reviewClaude = lib.mkEnableOption "send Claude actions, instructions and selected history to the configured native.reviewer (OpenAI or Google) for approval review";
    native.capture = lib.mkEnableOption "bounded previews and branch-local paging for oversized native results in direct shell roles and Herdr shell workers";
    native.recovery = lib.mkEnableOption "branch-local reminders and recall after ordinary Pi compaction";
    native.todo = lib.mkEnableOption "a visible task list that survives compaction and reload";
    native.web = lib.mkOption {
      type = lib.types.nullOr (lib.types.enum [ "exa" "openai" ]);
      default = null;
      example = "exa";
      description = "Search provider that receives the Researcher's web queries. Also lets that role read public pages. Null keeps it local.";
    };
    native.memory = lib.mkEnableOption "long-term notes that the agent keeps itself, for you and for each project";
    native.autoMode = lib.mkEnableOption "pi-automode review of shell and outside-path asks by native.reviewer";
    native.reviewer = lib.mkOption {
      type = lib.types.enum [ "luna" "gemini" ];
      default = "luna";
      description = ''
        Model that judges those asks. "luna" uses the OpenAI subscription. "gemini" sends the commands and recent messages
        to Google's paid Gemini Decision 2, with the key in ~/.config/pi-harness/gemini.key, and has no fallback.
      '';
    };
    native.sandbox = {
      enable = lib.mkEnableOption "bubblewrap around agent shell commands, in direct sessions and Herdr workers (requires autoMode)";
      writable = strings path [ "~/build" ] "Directories agent commands may write, besides the working directory, its Git data and /tmp.";
      hidden = strings path [ "~/.config/rclone" ] "Files and directories to hide, besides the built-in list of logins and saved conversations.";
      login = strings program [ "~/scripts/publish.sh" ] "Commands that may use the GitHub login, besides gh and git push, fetch, pull and clone.";
      outside = strings program [ "home-manager" ] "Commands that run outside the sandbox, after review, when they are the whole command.";
    };
    native.expandedRoles = lib.mkEnableOption "writable General and reviewed shell checks for specialists and Herdr workers (requires autoMode)";
    native.router = lib.mkOption {
      type = lib.types.enum [ "local" "gemini" "openai" ];
      default = "local";
      description = "Local rules or external Decisions on each unresolved user turn, including recent intent, with a separate private key.";
    };
    native.backend = lib.mkOption {
      type = lib.types.enum [ "portable" "herdr" ];
      default = "portable";
      description = "Select exactly one delegation host. Herdr is an experimental, operator-specific option.";
    };
    packages.directory = lib.mkOption {
      type = lib.types.nullOr lib.types.path;
      default = null;
      example = lib.literalExpression "../pi-packages";
      description = "Directory of Pi packages in this flake, kept by pi-pkg (installed when this is set). It need not exist yet.";
    };
    packages.managed = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      readOnly = true;
      internal = true;
      description = "npm names of the extensions this module already provides. pi-pkg refuses them.";
    };
    packages.tree = lib.mkOption {
      type = lib.types.package;
      readOnly = true;
      internal = true;
      description = "The added packages as linked into the Pi home. pi-pkg builds this before it switches.";
    };
    btw.enable = lib.mkEnableOption "load pi-btw for contextual tool-free side threads on the session's own subscription model";
    lowVerbosity = lib.mkEnableOption "concise replies without reducing reasoning effort";
    foldReads = lib.mkEnableOption "fold consecutive successful text inspections in the Pi TUI";
    tidy = lib.mkEnableOption "group calls and fold completed turns with pi-tidy instead of foldReads";
    betterRender = lib.mkEnableOption "render assistant Markdown with text-only pi-better-render in the Pi TUI";
    browser.enable = lib.mkEnableOption "pi-bench with isolated public static demo review in Chromium (x86_64 Linux)";
    team.references = lib.mkOption {
      type = lib.types.attrsOf lib.types.path;
      default = {};
      description = "Non-secret reference documents named in shared instructions. Only these files receive read grants.";
    };
    project.frontendDesign = lib.mkOption {
      type = lib.types.nullOr lib.types.path;
      default = null;
      description = "Optional, non-secret design guide for project Frontend prompts only.";
    };
  };
  config = lib.mkIf cfg.enable {
    home.packages = lib.optional (cfg.bench.enable || cfg.browser.enable) bench
      ++ lib.optional (cfg.packages.directory != null) packages.command;
    programs.pi-harness.packages = {
      inherit (packages) tree;
      managed = lib.optionals cfg.native.enable [ "@gotgenes/pi-permission-system" "pi-subagents" "pi-herdr-agents" ]
        ++ lib.optional autoMode "@czottmann/pi-automode"
        ++ lib.optional todo "@juicesharp/rpiv-todo"
        ++ lib.optional (web != null) "pi-web-access"
        ++ lib.optional claudeEnabled "pi-claude-bridge"
        ++ lib.optional cfg.btw.enable "pi-btw"
        ++ lib.optional cfg.tidy "pi-tidy"
        ++ lib.optional cfg.betterRender "pi-better-render";
    };
    xdg.configFile."pi-harness/usage.json" = lib.mkIf (cfg.usagePolicy != null) {
      text = builtins.toJSON cfg.usagePolicy;
    };
    assertions = [{
      assertion = replaced == [];
      message = "The Pi harness already manages ${lib.concatStringsSep ", " replaced}; remove it with pi-pkg.";
    } {
      assertion = cfg.usagePolicy == null || (with cfg.usagePolicy;
        notify < review && review < pause && pause < ceiling);
      message = "Pi usage thresholds require notify < review < pause < ceiling.";
    } {
      assertion = !(capture || recovery || todo || memory || autoMode || claudeEnabled || web != null || cfg.native.router != "local") || cfg.native.enable;
      message = "Capture, recovery, todo, memory, auto mode, web, Fable and Decisions require native roles.";
    } {
      assertion = modelPreset != "claude" || panes;
      message = "The Claude preset needs Herdr for managed Claude workers.";
    } {
      assertion = !reviewClaude || (autoMode && claudeEnabled);
      message = "Claude review requires autoMode and the Claude bridge.";
    } {
      assertion = !expandedRoles || autoMode;
      message = "Expanded roles require native.autoMode for shell review.";
    } {
      assertion = !cfg.native.sandbox.enable || autoMode;
      message = "The sandbox requires native.autoMode, which reviews the commands that may use a login or run outside.";
    } {
      assertion = !(cfg.tidy && cfg.foldReads);
      message = "Use either tidy or foldReads, not both.";
    } {
      assertion = !panes || cfg.native.enable;
      message = "Herdr requires native roles.";
    }];
    home.file = lib.optionalAttrs cfg.btw.enable {
        ".pi/agent/extensions/pi-btw".source = extensions.pi-btw;
      }
      // lib.optionalAttrs cfg.tidy {
        ".pi/agent/extensions/pi-tidy".source = extensions.pi-tidy;
      }
      // lib.optionalAttrs cfg.betterRender {
        ".pi/agent/extensions/pi-better-render".source = extensions.pi-better-render;
      }
      // lib.optionalAttrs cfg.foldReads {
        ".pi/agent/extensions/fold-reads.ts".source = ../extensions/fold-reads.ts;
      }
      // lib.optionalAttrs cfg.lowVerbosity {
        ".pi/agent/extensions/low-verbosity.ts".source = ../extensions/low-verbosity.ts;
      }
      // lib.optionalAttrs (cfg.native.enable && references != {}) {
        ".pi/agent/AGENTS.md".text = lib.mkAfter referenceList;
      }
      // lib.optionalAttrs installed {
        ".pi/agent/extensions/pi-packages".source = "${packages.tree}/extensions";
        ".pi/agent/skills/pi-packages".source = "${packages.tree}/skills";
        # Pi reads only the top of these two, so link each file beside the owner's own.
        ".pi/agent/prompts" = { source = "${packages.tree}/prompts"; recursive = true; };
        ".pi/agent/themes" = { source = "${packages.tree}/themes"; recursive = true; };
      }
      // lib.optionalAttrs panes {
        ".pi/agent/herdr-agents/config.json".text = builtins.toJSON {
          herdr.backend = "auto"; # Herdr Core in the app's terminals, else the classic CLI.
          spawning.maxDepth = 1;
          persistent.maxAgents = 2;
        };
      }
      // lib.optionalAttrs cfg.native.enable {
        ".pi/agent/extensions/pi-harness".source = native;
        ".pi/agent/extensions/autocompact.ts".source = autocompact;
        ".pi/agent/agents".source = "${project}/agents";
        ".pi/agent/extensions/subagent/config.json".source = "${project}/extensions/subagent/config.json";
        ".pi/agent/extensions/pi-permission-system/config.json".source = "${project}/extensions/pi-permission-system/config.json";
      };
  };
}
