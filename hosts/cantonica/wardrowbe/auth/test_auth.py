"""Only synthetic fixtures; never reads deployed secrets."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest

HERE = Path(__file__).resolve().parent


def load():
    path = HERE / 'auth.py'
    if not path.exists():
        raise AssertionError('auth helper has not been implemented')
    spec = importlib.util.spec_from_file_location('wardrowbe_auth', path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AuthTests(unittest.TestCase):
    def test_cli_selects_default_existing_or_explicit_new_account(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        auth = load()
        for arguments, username, create in (([], 'angela', False), (['michael'], 'michael', False),
                                             (['--add', 'michael'], 'michael', True)):
            with self.subTest(arguments=arguments), \
                    patch('sys.argv', ['auth.py', 'password', *arguments]), \
                    patch.object(auth.os, 'geteuid', return_value=0), \
                    patch.object(auth.pwd, 'getpwnam', return_value=SimpleNamespace(pw_uid=123)), \
                    patch.object(auth, 'password_prompt') as prompt:
                auth.main()
                self.assertEqual(prompt.call_args.kwargs, {'username': username, 'create': create})

    def test_default_account_is_angela_and_additional_accounts_are_preserved(self):
        auth = load()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth.bootstrap(root / 'secrets', root / 'users')
            data = json.loads((root / 'users/users.yml').read_text())
            self.assertEqual(set(data['users']), {'angela'})
            self.assertEqual(data['users']['angela']['displayname'], 'Angela')
            self.assertEqual(data['users']['angela']['email'], 'angela@cantonica.home.arpa')
            auth.set_password(root / 'secrets', root / 'users', 'fixture-angela-password')
            before = json.loads((root / 'users/users.yml').read_text())['users']['angela']
            with self.assertRaises(ValueError):
                auth.set_password(root / 'secrets', root / 'users', 'fixture-second-password', username='michael')
            auth.set_password(root / 'secrets', root / 'users', 'fixture-second-password', username='michael', create=True)
            auth.bootstrap(root / 'secrets', root / 'users')
            data = json.loads((root / 'users/users.yml').read_text())
            self.assertEqual(set(data['users']), {'angela', 'michael'})
            self.assertEqual(data['users']['angela'], before)
            self.assertTrue(auth.PasswordHasher().verify(data['users']['michael']['password'], 'fixture-second-password'))
            auth.set_password(root / 'secrets', root / 'users', 'fixture-updated-password', username='michael')
            data = json.loads((root / 'users/users.yml').read_text())
            self.assertEqual(data['users']['angela'], before)
            self.assertTrue(auth.PasswordHasher().verify(data['users']['michael']['password'], 'fixture-updated-password'))

    def test_account_creation_refuses_collisions_and_invalid_names_without_writing(self):
        auth = load()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth.bootstrap(root / 'secrets', root / 'users')
            path = root / 'users/users.yml'
            before = path.read_bytes()
            for username in ('angela', '../other', 'Other', '', 'a' * 33):
                with self.subTest(username=username), self.assertRaises(ValueError):
                    auth.set_password(root / 'secrets', root / 'users', 'fixture-new-password', username=username, create=True)
                self.assertEqual(path.read_bytes(), before)
            data = json.loads(before)
            data['users']['angela']['email'] = 'future@cantonica.home.arpa'
            path.write_text(json.dumps(data))
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                auth.set_password(root / 'secrets', root / 'users', 'fixture-new-password', username='future', create=True)
            self.assertEqual(path.read_bytes(), before)

    def test_bootstrap_is_private_persistent_and_has_no_known_password(self):
        auth = load()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth.bootstrap(root / 'secrets', root / 'users')
            files = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file() and p.name != '.lock'}
            auth.bootstrap(root / 'secrets', root / 'users')
            self.assertEqual(files, {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file() and p.name != '.lock'})
            for p in root.rglob('*'):
                self.assertEqual(p.stat().st_mode & 0o777, 0o700 if p.is_dir() else 0o600)
            user = json.loads((root / 'users/users.yml').read_text())['users'][auth.USER]
            self.assertEqual(user['email'], 'angela@cantonica.home.arpa')
            self.assertEqual(user['displayname'], 'Angela')
            self.assertTrue(user['password'].startswith('$argon2id$'))
            with self.assertRaises(auth.VerifyMismatchError):
                auth.PasswordHasher().verify(user['password'], 'wardrobe')
    def test_password_change_is_silent_persistent_and_private(self):
        auth = load()
        self.assertTrue(hasattr(auth, 'set_password'), 'password provisioning not implemented')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth.bootstrap(root / 'secrets', root / 'users')
            auth.set_password(root / 'secrets', root / 'users', 'fixture-long-password')
            first = (root / 'users/users.yml').read_bytes()
            auth.bootstrap(root / 'secrets', root / 'users')
            self.assertEqual(first, (root / 'users/users.yml').read_bytes())
            data = json.loads(first)
            self.assertTrue(auth.PasswordHasher().verify(data['users'][auth.USER]['password'], 'fixture-long-password'))
            self.assertNotIn(b'fixture-long-password', first)
            self.assertEqual((root / 'users/users.yml').stat().st_mode & 0o777, 0o600)
            with self.assertRaises(ValueError):
                auth.set_password(root / 'secrets', root / 'users', 'short')

    def test_runtime_header_uses_existing_secret_and_fails_closed(self):
        auth = load()
        self.assertTrue(hasattr(auth, 'render_header'), 'runtime header generation not implemented')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / 'state.json'
            state.write_text(json.dumps({'forward_auth_secret': 'a' * 64}))
            auth.render_header(state, root / 'runtime')
            target = root / 'runtime/forward-header.conf'
            self.assertEqual(target.read_text(), 'proxy_set_header X-Forward-Auth-Secret "' + 'a' * 64 + '";\n')
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            before = target.read_bytes()
            for invalid in ['', '{}', '{"forward_auth_secret":"bad\\\\\";"}']:
                state.write_text(invalid)
                with self.assertRaises((ValueError, KeyError)):
                    auth.render_header(state, root / 'runtime')
                self.assertEqual(before, target.read_bytes())
            state.unlink()
            with self.assertRaises(FileNotFoundError):
                auth.render_header(state, root / 'runtime')
    def test_lost_or_corrupt_persistent_data_never_rotates(self):
        auth = load()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth.bootstrap(root / 'secrets', root / 'users')
            original = (root / 'users/users.yml').read_bytes()
            for p in (root / 'secrets').iterdir():
                if p.name != '.lock':
                    p.unlink()
            with self.assertRaises(ValueError):
                auth.bootstrap(root / 'secrets', root / 'users')
            self.assertEqual(original, (root / 'users/users.yml').read_bytes())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth.bootstrap(root / 'secrets', root / 'users')
            before = (root / 'secrets/storage').read_bytes()
            (root / 'users/users.yml').write_text('{corrupt')
            with self.assertRaises(ValueError):
                auth.bootstrap(root / 'secrets', root / 'users')
            self.assertEqual(before, (root / 'secrets/storage').read_bytes())
            (root / 'users/users.yml').unlink()
            with self.assertRaises(ValueError):
                auth.bootstrap(root / 'secrets', root / 'users')

    def test_symlink_and_hardlink_files_are_refused(self):
        auth = load()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth.bootstrap(root / 'secrets', root / 'users')
            target = root / 'users/users.yml'
            backup = target.read_bytes()
            target.unlink()
            other = root / 'other'
            other.write_bytes(backup)
            target.symlink_to(other)
            with self.assertRaises(OSError):
                auth.bootstrap(root / 'secrets', root / 'users')
            target.unlink()
            os.link(other, target)
            with self.assertRaises(ValueError):
                auth.bootstrap(root / 'secrets', root / 'users')
    def test_real_tty_password_entry_is_silent_and_pipe_input_is_refused(self):
        import pty
        import select
        import sys
        import time
        import subprocess
        auth = load()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth.bootstrap(root / 'secrets', root / 'users')
            code = 'import sys; from auth import password_prompt; password_prompt(sys.argv[1],sys.argv[2])'
            env = {**os.environ, 'PYTHONPATH': str(HERE), 'PYTHONDONTWRITEBYTECODE': '1'}
            command = [sys.executable, '-c', code, str(root / 'secrets'), str(root / 'users')]
            refused = subprocess.run(command, input='do-not-use-this-password\n', text=True, capture_output=True, env=env)
            self.assertNotEqual(refused.returncode, 0)
            password = 'fixture-terminal-password'
            pid, fd = pty.fork()
            if pid == 0:
                os.execve(sys.executable, command, env)
            output = b''
            sent = 0
            deadline = time.monotonic() + 10
            try:
                while time.monotonic() < deadline:
                    if select.select([fd], [], [], 0.1)[0]:
                        try:
                            chunk = os.read(fd, 4096)
                        except OSError:
                            break
                        if not chunk:
                            break
                        output += chunk
                    if sent == 0 and b'New Wardrobe password' in output:
                        os.write(fd, (password + '\n').encode())
                        sent = 1
                    elif sent == 1 and b'Confirm password:' in output:
                        os.write(fd, (password + '\n').encode())
                        sent = 2
                else:
                    os.kill(pid, 15)
                _, status = os.waitpid(pid, 0)
                self.assertEqual(status, 0)
                self.assertEqual(sent, 2)
                self.assertNotIn(password.encode(), output)
                self.assertNotIn(b'$argon2', output)
                data = json.loads((root / 'users/users.yml').read_text())
                self.assertTrue(auth.PasswordHasher().verify(data['users'][auth.USER]['password'], password))
            finally:
                os.close(fd)


if __name__ == '__main__':
    unittest.main()
