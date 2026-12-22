"""Exercise local recovery without writing the real system authorization."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(os.environ.get("RECOVERY_DIR", Path(__file__).parent))
SCRIPT = ROOT / "restore-ssh.sh"
KEY = ROOT / "temporary-ssh-key.pub"


def executable(name):
    path = shutil.which(name)
    assert path is not None, f"Missing test dependency: {name}"
    return path


class RecoveryTest(unittest.TestCase):
    def run_recovery(self, host="cantonica", uid="0", now="20261222041000", args=()):
        self.assertTrue(SCRIPT.is_file(), "Recovery helper has not been implemented")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "original"
            original.write_text("original authorization\n")
            original.chmod(0o444)
            target = root / "installed"
            target.symlink_to(original)
            env = dict(os.environ, HOST=host, UID_FIXTURE=uid, NOW=now,
                       SCRIPT=str(SCRIPT), TARGET=str(target), RECORD=str(root / "args"),
                       REAL_INSTALL=executable("install"),
                       REAL_KEYGEN=executable("ssh-keygen"))
            fixture = '''
                hostname() { printf '%s\\n' "$HOST"; }
                id() { printf '%s\\n' "$UID_FIXTURE"; }
                date() { printf '%s\\n' "$NOW"; }
                install() {
                    printf '%s\\0' "$@" > "$RECORD"
                    "$REAL_INSTALL" -m 0444 -T "${@: -2:1}" "$TARGET"
                }
                ssh-keygen() {
                    if [ "$2" = /etc/ssh/ssh_host_ed25519_key.pub ]; then
                        echo 'host fingerprint fixture'
                    else
                        "$REAL_KEYGEN" "$@"
                    fi
                }
                source "$SCRIPT"
            '''
            result = subprocess.run([executable("bash"), "-c", fixture, "fixture", *args],
                                    env=env, text=True, capture_output=True)
            changed = not target.is_symlink()
            content = target.read_text()
            record = (root / "args").read_bytes().split(b"\0")[:-1] if changed else []
            self.assertEqual(original.read_text(), "original authorization\n")
            return result, changed, content, [value.decode() for value in record]

    def test_installs_exact_declared_key_without_following_store_link(self):
        result, changed, content, args = self.run_recovery()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(changed)
        self.assertEqual(content, KEY.read_text())
        self.assertEqual(args[:7], ["-o", "root", "-g", "root", "-m", "0444", "-T"])
        self.assertEqual(args[-1], "/etc/ssh/authorized_keys.d/inigo")
        self.assertTrue(content.startswith(
            'restrict,from="100.69.193.7",expiry-time="20261223050000Z" ssh-ed25519 '))
        self.assertEqual(len(content.splitlines()), 1)
        self.assertIn("host fingerprint fixture", result.stdout)

    def test_refuses_wrong_host_nonroot_and_arguments(self):
        for host, uid, args in (("ferrix", "0", ()), ("cantonica", "1000", ()),
                                ("cantonica", "0", ("extra",))):
            with self.subTest(host=host, uid=uid, args=args):
                result, changed, _, _ = self.run_recovery(host=host, uid=uid, args=args)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(changed)

    def test_expiry_boundary_and_invalid_clock(self):
        result, changed, _, _ = self.run_recovery(now="20261223045959")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(changed)
        for now in ("20261223050000", "20270101000000", "20260317000000", "invalid"):
            with self.subTest(now=now):
                result, changed, _, _ = self.run_recovery(now=now)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(changed)


if __name__ == "__main__":
    unittest.main()
