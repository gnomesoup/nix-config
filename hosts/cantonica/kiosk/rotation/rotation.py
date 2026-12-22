"""Cantonica rotation policy and bounded, shell-free Sway IPC."""

import json
import os
import re
import subprocess

TRANSFORMS = {"normal": "normal", "bottom-up": "180", "left-up": "270", "right-up": "90"}


class Sway:
    def __init__(self, executable, output="eDP-1"):
        if not os.path.isabs(executable) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", output):
            raise ValueError("absolute swaymsg path and a literal output name required")
        self.executable, self.output = executable, output
        self.geometry = None

    def ipc(self, kind, *arguments):
        result = subprocess.run([self.executable, "-r", "-t", kind, *arguments],
                                capture_output=True, text=True, timeout=2, check=True)
        return json.loads(result.stdout)

    def command(self, command):
        result = self.ipc("command", command)
        return (isinstance(result, list) and bool(result)
                and all(isinstance(r, dict) and r.get("success") is True for r in result))

    def current(self):
        return next((o for o in self.ipc("get_outputs")
                     if o.get("name") == self.output and o.get("active")), None)

    def apply(self, orientation):
        try:
            output = self.current()
            if not output:
                self.geometry = None
                return False
            transform = TRANSFORMS[orientation]
            if output["transform"] != transform:
                self.geometry = None
                if not self.command(f"output {self.output} transform {transform}"):
                    return False
                output = self.current()
                if not output or output["transform"] != transform:
                    return False
            rect = output["rect"]

            def wifi_ids(node):
                found = [int(node["id"])] if node.get("app_id") == "com.mmjo.cantonica.wifi" else []
                for child in node.get("nodes", []) + node.get("floating_nodes", []):
                    found.extend(wifi_ids(child))
                return found

            ids = wifi_ids(self.ipc("get_tree"))
            geometry = (transform, tuple(rect[k] for k in ("x", "y", "width", "height")), tuple(ids))
            if geometry != self.geometry:
                width = max(1, round(rect["width"] * .86))
                height = max(1, min(500, rect["height"] - 76 - 300))
                x, y = rect["x"] + round(rect["width"] * .07), rect["y"] + 76
                for ident in ids:
                    prefix = f"[con_id={ident}]"
                    if not self.command(f"{prefix} resize set width {width} px height {height} px; "
                                        f"{prefix} move absolute position {x} px {y} px"):
                        return False
                self.geometry = geometry
            return True
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            self.geometry = None
            return False


class Controller:
    def __init__(self, sway, schedule, publish, locked=False):
        self.sway, self.schedule, self.publish = sway, schedule, publish
        self.latest = self.last_applied = None
        self.generation = 0
        self.pending = False
        self.locked = locked

    def reading(self, orientation):
        if orientation not in TRANSFORMS:
            return
        self.latest = orientation
        self.generation += 1
        self.pending = True
        generation = self.generation

        def settled():
            if generation == self.generation:
                self.pending = False
                self.reconcile()
            return False

        self.schedule(settled)

    def reconcile(self):
        if not self.locked and not self.pending and self.latest:
            if self.sway.apply(self.latest):
                self.last_applied = self.latest
        self.publish()
        return True

    def toggle(self):
        self.locked = not self.locked
        self.generation += 1
        self.pending = False
        self.reconcile()
        return True

    def unavailable(self):
        self.generation += 1
        self.pending = False
        self.latest = self.last_applied = None
        self.publish()
