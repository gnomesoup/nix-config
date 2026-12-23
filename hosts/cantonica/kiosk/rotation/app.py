"""Command-line interface and private, atomic Waybar state."""
import argparse
import json
import os
from pathlib import Path
import stat
import tempfile

from rotation import Sway, TRANSFORMS


class State:
    def __init__(self, runtime):
        directory = Path(runtime) / "inigo-rotation"
        directory.mkdir(mode=0o700, exist_ok=True)
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("rotation state directory must be private and owned by this user")
        self.path = directory / "state.json"

    def read(self):
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def write(self, controller, running=True):
        data = dict(locked=controller.locked, latest=controller.latest,
                    applied=controller.last_applied, running=running, pid=os.getpid())
        fd, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=".state-")
        try:
            with os.fdopen(fd, "w") as stream:
                json.dump(data, stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def status(self):
        data = self.read()
        alive = False
        if data.get("running"):
            try:
                pid = data.get("pid")
                if isinstance(pid, int) and pid > 0:
                    os.kill(pid, 0)
                    alive = True
            except OSError:
                pass
        text = "Locked" if data.get("locked") else "Auto"
        if not alive:
            text = "Offline"
        detail = data.get("applied") or "waiting for sensor/output"
        return dict(text=text, alt=text.lower(), tooltip=f"Rotation: {text} — {detail}",
                    **{"class": text.lower()})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="print one Waybar JSON object")
    apply = commands.add_parser("apply", help="one-shot rotation, no sensor access")
    apply.add_argument("orientation", choices=TRANSFORMS)
    daemon = commands.add_parser("daemon", help="monitor sensor; SIGUSR1 toggles lock")
    for command in (apply, daemon):
        command.add_argument("--output", default="eDP-1")
        command.add_argument("--swaymsg", default=os.environ.get("CANTONICA_SWAYMSG"))
    args = parser.parse_args(argv)
    try:
        if args.command == "status":
            print(json.dumps(State(os.environ["XDG_RUNTIME_DIR"]).status()))
            return 0
        if not args.swaymsg:
            parser.error("--swaymsg ABSOLUTE_PATH is required outside the Nix wrapper")
        sway = Sway(args.swaymsg, args.output)
        if args.command == "daemon":
            from runtime import run
            return run(sway, State(os.environ["XDG_RUNTIME_DIR"]))
        return 0 if sway.apply(args.orientation) else 1
    except (OSError, ValueError, KeyError):
        parser.exit(1, "Rotation unavailable; check runtime directory and session environment.\n")


if __name__ == "__main__":
    raise SystemExit(main())
