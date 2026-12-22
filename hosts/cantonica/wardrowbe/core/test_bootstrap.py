"""Synthetic local-only secrets; never reads deployment state."""
import importlib.util
import json
import os
from pathlib import Path
import re
import tempfile
import unittest

HERE = Path(__file__).parent


class BootstrapTests(unittest.TestCase):
    def bootstrap(self, directory):
        path = HERE / "bootstrap.py"
        self.assertTrue(path.exists(), "runtime secret bootstrap is not implemented")
        spec = importlib.util.spec_from_file_location("bootstrap", path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.bootstrap(directory)

    def test_private_persistent_consistent_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "secrets"
            self.bootstrap(directory)
            state = json.loads((directory / "state.json").read_text())
            self.assertEqual(set(state), {"postgres_password", "secret_key", "nextauth_secret", "forward_auth_secret"})
            self.assertTrue(all(re.fullmatch(r"[0-9a-f]{64}", v) for v in state.values()))
            self.assertEqual(len(set(state.values())), 4)
            snapshots = {p.name: p.read_bytes() for p in directory.iterdir() if p.is_file()}
            self.bootstrap(directory)
            self.assertEqual(snapshots, {p.name: p.read_bytes() for p in directory.iterdir() if p.is_file()})
            self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
            for p in directory.iterdir():
                self.assertEqual(p.stat().st_mode & 0o777, 0o600)
                self.assertEqual(p.stat().st_uid, os.geteuid())
            def env(name):
                return dict(line.split("=", 1) for line in (directory / name).read_text().splitlines())
            self.assertEqual(env("postgres.env")["POSTGRES_PASSWORD"], state["postgres_password"])
            self.assertEqual(env("backend.env")["SECRET_KEY"], state["secret_key"])
            self.assertEqual(env("frontend.env")["NEXTAUTH_SECRET"], state["nextauth_secret"])
            for name in ("backend.env", "frontend.env"):
                self.assertEqual(env(name)["FORWARD_AUTH_SECRET"], state["forward_auth_secret"])
            self.assertEqual(env("backend.env")["DATABASE_URL"], "postgresql+asyncpg://wardrobe:" + state["postgres_password"] + "@wardrowbe-postgres:5432/wardrobe")


    def test_repairs_envs_and_modes_without_rotation(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "secrets"
            self.bootstrap(directory)
            state = (directory / "state.json").read_bytes()
            (directory / "backend.env").unlink()
            (directory / "frontend.env").write_text("incomplete=write\n")
            directory.chmod(0o755)
            (directory / "state.json").chmod(0o644)
            self.bootstrap(directory)
            self.assertEqual(state, (directory / "state.json").read_bytes())
            self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
            self.assertTrue((directory / "backend.env").read_text().startswith("DATABASE_URL="))
            self.assertEqual((directory / "state.json").stat().st_mode & 0o777, 0o600)

    def test_missing_or_corrupt_state_refuses_rotation(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "secrets"
            self.bootstrap(directory)
            env = (directory / "backend.env").read_bytes()
            (directory / "state.json").unlink()
            with self.assertRaises(ValueError):
                self.bootstrap(directory)
            self.assertFalse((directory / "state.json").exists())
            for invalid in ("not JSON", "{}", json.dumps(dict.fromkeys(("postgres_password", "secret_key", "nextauth_secret", "forward_auth_secret"), "short"))):
                (directory / "state.json").write_text(invalid)
                with self.assertRaises(ValueError):
                    self.bootstrap(directory)
                self.assertEqual((directory / "backend.env").read_bytes(), env)

    def test_rejects_symlink_directory_and_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "target"
            target.mkdir()
            directory = root / "secrets"
            directory.symlink_to(target, target_is_directory=True)
            with self.assertRaises(OSError):
                self.bootstrap(directory)
            self.assertEqual(list(target.iterdir()), [])
            directory.unlink()
            self.bootstrap(directory)
            (directory / "state.json").unlink()
            victim = root / "victim"
            victim.write_text("unchanged")
            (directory / "state.json").symlink_to(victim)
            with self.assertRaises(OSError):
                self.bootstrap(directory)
            self.assertEqual(victim.read_text(), "unchanged")

    def test_lost_secrets_refuse_to_rekey_existing_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "postgres").mkdir()
            (root / "postgres" / "PG_VERSION").write_text("15\n")
            with self.assertRaises(ValueError):
                self.bootstrap(root / "secrets")
            self.assertFalse((root / "secrets" / "state.json").exists())

    def test_concurrent_bootstrap_serializes_and_cli_is_silent(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "secrets"
            processes = [subprocess.Popen([sys.executable, str(HERE / "bootstrap.py"), str(directory)], stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(6)]
            for p in processes:
                stdout, stderr = p.communicate(timeout=15)
                self.assertEqual(p.returncode, 0)
                self.assertEqual(stdout, b"")
                self.assertEqual(stderr, b"")
            self.bootstrap(directory)


if __name__ == "__main__":
    unittest.main()
