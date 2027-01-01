{
  lib,
  runCommand,
  hermes,
  homeDocuments,
  expectedRevision,
}:

let
  hermesPackage = hermes.package;
  homeAssistantFiles = lib.filterAttrs (
    name: _: lib.hasPrefix "plugins/homeassistant/" name
  ) hermes.hermesHomeFiles;
in
runCommand "hermes-version-check" { } ''
  export HERMES_HOME="$TMPDIR/hermes"
  export HERMES_BUNDLED_PLUGINS="$TMPDIR/bundled"
  export HERMES_INSTALL_ROOT=${hermesPackage}/share/hermes-agent
  export HASS_TOKEN=test-fixture HASS_URL=http://127.0.0.1:9
  mkdir -p "$HERMES_HOME" "$HERMES_BUNDLED_PLUGINS"
  ${lib.concatStringsSep "\n" (
    map (name: ''
      install -D ${homeDocuments}/${name} "$HERMES_HOME/${name}"
    '') (builtins.attrNames homeAssistantFiles)
  )}
  printf '%s\n' ${
    lib.escapeShellArg (builtins.toJSON { inherit (hermes.settings) plugins; })
  } > "$HERMES_HOME/config.yaml"
  ${hermesPackage.hermesVenv}/bin/python3 - '${hermesPackage.version}' '${expectedRevision}' <<'PY'
  import os
  import sys
  from pathlib import Path
  from types import SimpleNamespace

  import yaml
  from gateway.platform_registry import platform_registry
  from hermes_cli.left_core_migration import plugin_present
  from hermes_cli.plugins import discover_plugins
  from hermes_cli.plugins_cmd_catalog import catalog_hermes_error
  from hermes_cli.plugins_manifest import requires_hermes_error, running_hermes_version
  from hermes_cli.version_info import get_version_info
  from tools.registry import registry

  home = Path(os.environ["HERMES_HOME"])
  assert plugin_present("homeassistant", home), "Migration cannot see the managed plugin"
  manifest = yaml.safe_load((home / "plugins/homeassistant/plugin.yaml").read_text())
  assert isinstance(manifest, dict), "Deployed Home Assistant manifest is not a YAML mapping"
  entry = SimpleNamespace(name=manifest["name"], requires_hermes=manifest["requires_hermes"])
  for error in (catalog_hermes_error(entry), requires_hermes_error(manifest)):
      assert error is None, error
  assert running_hermes_version() == sys.argv[1], "Install stamp must match the package version"
  assert get_version_info().commit == sys.argv[2], "Install stamp must keep the pinned revision"
  discover_plugins()
  platform = platform_registry.get("homeassistant")
  assert platform is not None and platform.check_fn(), "Home Assistant platform or dependencies missing"
  assert all(registry.get_entry(name) for name in manifest["provides_tools"]), "Home Assistant tools missing"
  PY
  touch "$out"
''
