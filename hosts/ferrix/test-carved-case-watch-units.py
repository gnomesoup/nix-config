"""Check the generated Ferrix units, not a second copy of their declarations."""

import configparser
import json
import shlex
import sys


GATEWAY = "hermes-agent.service"
PROVISION = "inigo-zulip-provision.service"
WATCH = "inigo-carved-case-watch.service"
TIMER = "inigo-carved-case-watch.timer"
CALENDAR = "Mon..Fri *-*-* 11..14:00/15:00 America/New_York"


def parse(units, name):
    assert units.get(name), f"Missing independent unit: {name}"
    unit = configparser.ConfigParser(interpolation=None, strict=False)
    unit.read_string(units[name])
    return unit


def dependencies(unit):
    keys = (
        "Requires", "Wants", "Requisite", "BindsTo", "After", "Before",
        "PartOf", "Upholds", "PropagatesStopTo", "StopPropagatedFrom",
        "Conflicts",
    )
    return {
        name
        for key in keys
        for name in unit.get("Unit", key, fallback="").split()
    }


def verify(units):
    gateway = parse(units, GATEWAY)
    assert PROVISION in gateway.get("Unit", "Requires", fallback="").split()
    assert PROVISION in gateway.get("Unit", "After", fallback="").split()

    forbidden = {GATEWAY, PROVISION, "hermes-backend.service", "zulip.service"}
    watch = parse(units, WATCH)
    timer = parse(units, TIMER)
    for name, unit in ((WATCH, watch), (TIMER, timer)):
        assert not dependencies(unit) & forbidden, f"{name} depends on chat"
    assert WATCH not in dependencies(gateway), "Gateway must not depend on watch"
    assert TIMER not in dependencies(gateway), "Gateway must not depend on timer"

    assert watch.get("Service", "Type") == "oneshot"
    assert watch.get("Service", "User") == "inigo"
    assert watch.get("Service", "Group") == "inigo"
    assert watch.get("Service", "Restart") == "no"
    assert "/bin/inigo-carved-case-watch" in watch.get("Service", "ExecStart")
    assert watch.get("Service", "ProtectSystem") == "strict"
    assert watch.get("Service", "ReadWritePaths").strip() == (
        "/var/lib/inigo/.hermes/price-watches"
    )
    # Nix renders Environment as repeated directives, all of which systemd uses.
    environment = dict(
        token.split("=", 1)
        for line in units[WATCH].splitlines()
        if line.startswith("Environment=")
        for token in shlex.split(line.split("=", 1)[1])
    )
    assert environment["HOME"] == "/var/lib/inigo"
    assert environment["HERMES_HOME"] == "/var/lib/inigo/.hermes"
    assert timer.get("Timer", "Unit") == WATCH
    assert timer.get("Timer", "OnCalendar") == CALENDAR
    assert timer.get("Timer", "Persistent").lower() == "false"


if __name__ == "__main__":
    verify(json.load(sys.stdin))
    print("PASS: gateway provisioning gate, independent checker, and schedule")
