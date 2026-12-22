"""Exercise the evaluated migration shell with inert command-boundary stubs.

No Podman executable or real containers are used, and deployment secrets are not
opened. This tests the actual Nix-generated script, not a rewritten algorithm.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

class MigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        supplied = os.environ.get("WARDROWBE_MIGRATION_SCRIPT")
        if supplied:
            cls.script = Path(supplied).read_text()
            return
        result = subprocess.run([
            "nix", "eval", "--impure", "--raw", "--expr", '''
              let n = (builtins.getFlake (toString ./.)).inputs.nixpkgs.outPath;
              in (import (n + "/nixos/lib/eval-config.nix") {
                system = "x86_64-linux";
                modules = [ ./hosts/cantonica/wardrowbe-core.nix {
                  cantonica.wardrowbe.enable = true;
                  system.stateVersion = "26.05";
                } ];
              }).config.systemd.services.wardrowbe-migrate.script
            '''
        ], cwd=Path(__file__).resolve().parents[4], text=True, capture_output=True, check=True)
        cls.script = result.stdout

    def run_script(self, mode):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stub = root / "podman"
            stub.write_text("#!" + sys.executable + "\n" + '''
import json, os, sys
args = sys.argv[1:]
with open(os.environ["CALL_LOG"], "a") as f:
    f.write(json.dumps(args) + "\\n")
mode = os.environ["MODE"]
if args[:2] == ["exec", "wardrowbe-postgres"]:
    sys.exit(1 if mode == "db-down" else 0)
if args[:2] == ["exec", "wardrowbe-redis"]:
    print("NO" if mode == "redis-down" else "PONG")
    sys.exit(0)
if args[0] == "run":
    sys.exit(23 if mode == "migration-fails" else 0)
sys.exit(99)
''')
            stub.chmod(0o755)
            sleep = root / "sleep"
            sleep.write_text("#!/bin/sh\nexit 0\n")
            sleep.chmod(0o755)
            log = root / "calls.jsonl"
            bash = shutil.which("bash")
            assert bash is not None, "bash is required for migration script tests"
            result = subprocess.run([bash, "-eu", "-c", self.script], env={**os.environ, "PATH": str(root) + os.pathsep + os.environ["PATH"], "CALL_LOG": str(log), "MODE": mode}, text=True, capture_output=True, timeout=15)
            return result, [json.loads(line) for line in log.read_text().splitlines()]

    def test_ready_runs_exact_migration_without_entrypoint_override(self):
        result, calls = self.run_script("ready")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(len(calls), 3)
        migration = calls[-1]
        self.assertEqual(migration[-3:], ["alembic", "upgrade", "head"])
        self.assertIn("--pull=missing", migration)
        self.assertIn("--network=wardrowbe", migration)
        self.assertFalse(any("entrypoint" in arg or "privileged" in arg for arg in migration))

    def test_db_failure_blocks_migration(self):
        result, calls = self.run_script("db-down")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(calls), 90)
        self.assertFalse(any(c[0] == "run" for c in calls))

    def test_redis_failure_blocks_migration(self):
        result, calls = self.run_script("redis-down")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(calls), 180)
        self.assertFalse(any(c[0] == "run" for c in calls))

    def test_migration_failure_propagates(self):
        result, calls = self.run_script("migration-fails")
        self.assertEqual(result.returncode, 23)
        self.assertEqual(len(calls), 3)


if __name__ == "__main__":
    unittest.main()
