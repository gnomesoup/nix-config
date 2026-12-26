{
  config,
  lib,
  pkgs,
  piPackage ? pkgs.pi-coding-agent,
  ...
}:
let
  jsonFormat = pkgs.formats.json { };
  piNpmPrefix = "${config.home.homeDirectory}/.pi/agent/npm-global";
  piNpm = pkgs.writeShellApplication {
    name = "pi-npm";
    runtimeInputs = [ pkgs.nodejs ];
    text = ''
      exec ${pkgs.nodejs}/bin/npm --prefix ${lib.escapeShellArg piNpmPrefix} "$@"
    '';
  };
  # Keep pi-ask in-tree so its behavior changes atomically with this configuration.
  piAsk = ./pi/pi-ask;
  piSearxng = pkgs.fetchzip {
    url = "https://registry.npmjs.org/@oresk/pi-searxng/-/pi-searxng-0.2.2.tgz";
    hash = "sha256-Y16jSAASonC/1tmc9qkS3MTDWrazc8i7ntJKtZsmrCc=";
  };
  piSearxngSettingsFile = jsonFormat.generate "pi-searxng.jsonc" {
    searxngUrl = "https://search.tailbb897.ts.net";
  };
  piSettings = {
    defaultModel = "gpt-6.2-sol";
    defaultProvider = "openai-codex";
    defaultThinkingLevel = "high";
    npmCommand = [ "${piNpm}/bin/pi-npm" ];
    packages = [
      "${piAsk}"
      "npm:pi-openai-codex-usage@0.1.2"
      "${piSearxng}"
    ];
  };
  piAskSettings = {
    model = "openai-codex/luna";
  };
  piSettingsFile = jsonFormat.generate "pi-settings.json" piSettings;
  piAskSettingsFile = jsonFormat.generate "pi-ask.json" piAskSettings;
in
{
  home.packages = [
    pkgs.mcp-nixos
    piPackage
    pkgs.prettier
  ];

  home.file = {
    ".pi/agent/AGENTS.md".source = ./pi/AGENTS.md;
    ".pi/agent/pi-searxng.jsonc".source = piSearxngSettingsFile;
    ".pi/agent/extensions/color-swatches.ts".source = ./pi/extensions/color-swatches.ts;
    ".pi/agent/extensions/color-swatches-parser-plan.md".source =
      ./pi/extensions/color-swatches-parser-plan.md;
    ".pi/agent/extensions/lite-mode.ts".source = ./pi/extensions/lite-mode.ts;
    ".pi/agent/extensions/think.ts".source = ./pi/extensions/think.ts;
    ".pi/agent/prompts/cleanup.md" = {
      source = ./pi/prompts/cleanup.md;
      force = true;
    };
    ".pi/agent/skills/markdown-formatting" = {
      source = ./pi/skills/markdown-formatting;
      force = true;
    };
    ".pi/agent/skills/worktree-cleanup" = {
      source = ./pi/skills/worktree-cleanup;
      force = true;
    };
  };

  # Write a normal file instead of a Home Manager symlink. Pi records transient
  # runtime fields such as changelog state in settings.json; each rebuild
  # reasserts this declarative configuration.
  home.activation.configurePi = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
    settings=${lib.escapeShellArg "${config.home.homeDirectory}/.pi/agent/settings.json"}
    ask_settings=${lib.escapeShellArg "${config.home.homeDirectory}/.pi/agent/pi-ask.json"}
    settings_dir="$(${pkgs.coreutils}/bin/dirname "$settings")"
    tmp="$settings.tmp"
    ask_tmp="$ask_settings.tmp"

    if [ -n "''${DRY_RUN_CMD:-}" ]; then
      echo "Would write pi settings to $settings"
      echo "Would write pi ask settings to $ask_settings"
    else
      ${pkgs.coreutils}/bin/mkdir -p "$settings_dir" ${lib.escapeShellArg piNpmPrefix}
      ${pkgs.coreutils}/bin/install -m 0644 ${piSettingsFile} "$tmp"
      ${pkgs.coreutils}/bin/mv "$tmp" "$settings"
      ${pkgs.coreutils}/bin/install -m 0644 ${piAskSettingsFile} "$ask_tmp"
      ${pkgs.coreutils}/bin/mv "$ask_tmp" "$ask_settings"
    fi
  '';
}
