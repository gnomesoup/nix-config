{
  config,
  lib,
  pkgs,
  ...
}:
let
  keys = config.vimBindingKeys;
  orchestration = pkgs.callPackage ./pi/extensions/herdr-orchestration/package.nix { };
  herdrPiIntegration = pkgs.runCommand "herdr-pi-integration" { } ''
    export HOME="$TMPDIR/home"
    export PI_CODING_AGENT_DIR="$TMPDIR/pi"

    mkdir -p "$HOME" "$PI_CODING_AGENT_DIR/extensions"
    ${lib.getExe pkgs.herdr} integration install pi

    mkdir -p "$out"
    cp "$PI_CODING_AGENT_DIR/extensions/herdr-agent-state.ts" "$out/herdr-agent-state.ts"
  '';
in
{
  programs.herdr = {
    enable = true;
    package = pkgs.herdr;
    settings = {
      onboarding = false;
      update = {
        version_check = false;
        manifest_check = false;
      };
      theme = {
        name = "terminal";
        custom = {
          sidebar_bg = "#212026";
          active_row_bg = "#444155";
          selection_bg = "#34363b";
          panel_bg = "reset";
          accent = "#4f97d7";
          red = "#e0211d";
          green = "#52AD70";
        };
      };
      ui.toast = {
        delivery = "herdr";
        delay_seconds = 1;
        herdr.position = "bottom-right";
      };
      keys = {
        switch_workspace = lib.mkDefault "super+1..9";
        copy_mode = "prefix+c";
        edit_scrollback = "prefix+shift+e";
        new_tab = "prefix+t";

        focus_pane_left = "prefix+${keys.left}";
        focus_pane_down = "prefix+${keys.down}";
        focus_pane_up = "prefix+${keys.up}";
        focus_pane_right = "prefix+${keys.right}";

        swap_pane_left = "prefix+alt+${keys.left}";
        swap_pane_down = "prefix+alt+${keys.down}";
        swap_pane_up = "prefix+alt+${keys.up}";
        swap_pane_right = "prefix+alt+${keys.right}";

        navigate_pane_left = keys.left;
        navigate_pane_down = keys.down;
        navigate_pane_up = keys.up;
        navigate_pane_right = keys.right;

        command = [
          {
            key = "ctrl+${keys.left}";
            type = "plugin_action";
            command = "herdr-nvim-nav.left";
          }
          {
            key = "ctrl+${keys.down}";
            type = "plugin_action";
            command = "herdr-nvim-nav.down";
          }
          {
            key = "ctrl+${keys.up}";
            type = "plugin_action";
            command = "herdr-nvim-nav.up";
          }
          {
            key = "ctrl+${keys.right}";
            type = "plugin_action";
            command = "herdr-nvim-nav.right";
          }
        ];
      }
      // lib.optionalAttrs (config.vimBindingKeyboardLayout == "colemak-dh") {
        next_tab = "prefix+right";
      };
    };
  };

  home.activation.linkHerdrNvimNav = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
    # Update the on-disk registry without contacting a potentially older running server.
    (
      herdrSocketDir="$(${lib.getExe' pkgs.coreutils "mktemp"} --directory)"
      trap '${lib.getExe' pkgs.coreutils "rm"} --recursive --force "$herdrSocketDir"' EXIT
      $DRY_RUN_CMD ${lib.getExe' pkgs.coreutils "env"} \
        HERDR_SOCKET_PATH="$herdrSocketDir/herdr.sock" \
        ${lib.getExe pkgs.herdr} plugin link ${lib.escapeShellArg "${pkgs.herdr-nvim-nav}"}
    )
  '';

  home.file = {
    ".pi/agent/extensions/herdr-agent-state.ts".source = "${herdrPiIntegration}/herdr-agent-state.ts";
    ".pi/agent/extensions/herdr-orchestration".source = orchestration;
    ".pi/agent/skills/herdr".source = "${pkgs.herdr}/share/skills/herdr/herdr";
    ".pi/agent/skills/herdr-orchestration".source = ./pi/skills/herdr-orchestration;
  };
}
