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


def seed(auth, root):
    auth.set_password(root / 'secrets', root / 'users', 'fixture-first-password',
                      username='first', create=True, email='first@example.com')


class AuthTests(unittest.TestCase):
    def test_oidc_keys_are_private_stable_and_partial_state_is_refused(self):
        auth = load()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'auth'
            auth.bootstrap_oidc(root)
            paths = [root / 'oidc' / name for name in ('hmac', 'signing-key.pem')]
            before = [p.read_bytes() for p in paths]
            auth.bootstrap_oidc(root)
            self.assertTrue(before == [p.read_bytes() for p in paths])
            self.assertEqual((root / 'oidc').stat().st_mode & 0o777, 0o700)
            self.assertTrue(all(p.stat().st_mode & 0o777 == 0o600 for p in paths))
            paths[0].unlink()
            with self.assertRaises(FileNotFoundError):
                auth.bootstrap_oidc(root)
            self.assertFalse(paths[0].exists())
            self.assertTrue(paths[1].read_bytes() == before[1])

    def test_fresh_bootstrap_does_not_create_any_user(self):
        auth = load()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth.bootstrap(root / 'secrets', root / 'users')
            self.assertEqual(json.loads((root / 'users/users.yml').read_text()), {'users': {}})
            self.assertFalse(auth.has_users(root / 'users'))
            seed(auth, root)
            self.assertTrue(auth.has_users(root / 'users'))

    def test_cli_selects_named_existing_or_explicit_new_account(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        auth = load()
        for arguments, username, create, email in (
            (['michael'], 'michael', False, None),
            (['--add', 'michael', '--email', 'michael@example.com'],
             'michael', True, 'michael@example.com'),
        ):
            with self.subTest(arguments=arguments), \
                    patch('sys.argv', ['auth.py', 'password', *arguments]), \
                    patch.object(auth.os, 'geteuid', return_value=0), \
                    patch.object(auth.pwd, 'getpwnam', return_value=SimpleNamespace(pw_uid=123)), \
                    patch.object(auth, 'password_prompt') as prompt:
                auth.main()
                self.assertEqual(prompt.call_args.kwargs, {'username': username, 'create': create, 'email': email})
        for arguments in ([], ['--add', 'michael'], ['--add', 'michael', '--email', 'invalid']):
            with patch('sys.argv', ['auth.py', 'password', *arguments]), \
                    patch.object(auth, 'password_prompt') as prompt, self.assertRaises(SystemExit):
                auth.main()
            prompt.assert_not_called()

    def test_creation_with_email_persists_and_password_reset_keeps_email(self):
        auth = load()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            secrets, users = root / 'secrets', root / 'users'
            auth.bootstrap(secrets, users)
            seed(auth, root)
            path = users / 'users.yml'
            before = path.read_bytes()
            for email in (None, '', 'not-an-email', 'First@EXAMPLE.com', 'michael\x01@example.com'):
                with self.subTest(email=email), self.assertRaises(ValueError):
                    auth.set_password(secrets, users, 'fixture-password', username='michael',
                                      create=True, email=email)
                self.assertEqual(path.read_bytes(), before)
            with self.assertRaises(ValueError):
                auth.set_password(secrets, users, 'fixture-password', username='first', email='other@example.com')
            self.assertEqual(path.read_bytes(), before)
            auth.set_password(secrets, users, 'fixture-password', username='michael',
                              create=True, email='michael@example.com')
            auth.bootstrap(secrets, users)
            auth.set_password(secrets, users, 'fixture-new-password', username='michael')
            data = json.loads(path.read_text())['users']
            self.assertEqual(data['michael']['email'], 'michael@example.com')
            self.assertEqual(data['first'], json.loads(before)['users']['first'])

    def test_existing_accounts_are_preserved(self):
        auth = load()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth.bootstrap(root / 'secrets', root / 'users')
            seed(auth, root)
            data = json.loads((root / 'users/users.yml').read_text())
            self.assertEqual(set(data['users']), {'first'})
            self.assertEqual(data['users']['first']['displayname'], 'First')
            self.assertEqual(data['users']['first']['email'], 'first@example.com')
            auth.set_password(root / 'secrets', root / 'users', 'fixture-angela-password', username='first')
            before = json.loads((root / 'users/users.yml').read_text())['users']['first']
            with self.assertRaises(ValueError):
                auth.set_password(root / 'secrets', root / 'users', 'fixture-second-password', username='michael')
            auth.set_password(root / 'secrets', root / 'users', 'fixture-second-password', username='michael', create=True, email='michael@example.com')
            auth.bootstrap(root / 'secrets', root / 'users')
            data = json.loads((root / 'users/users.yml').read_text())
            self.assertEqual(set(data['users']), {'first', 'michael'})
            self.assertEqual(data['users']['first'], before)
            self.assertTrue(auth.PasswordHasher().verify(data['users']['michael']['password'], 'fixture-second-password'))
            auth.set_password(root / 'secrets', root / 'users', 'fixture-updated-password', username='michael')
            data = json.loads((root / 'users/users.yml').read_text())
            self.assertEqual(data['users']['first'], before)
            self.assertTrue(auth.PasswordHasher().verify(data['users']['michael']['password'], 'fixture-updated-password'))

    def test_update_email_preserves_other_users_and_passwords(self):
        auth = load()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth.bootstrap(root / 'secrets', root / 'users')
            seed(auth, root)
            auth.set_password(root / 'secrets', root / 'users', 'fixture-other-password',
                              username='other', create=True, email='other@example.com')
            path = root / 'users/users.yml'
            expected = json.loads(path.read_text())
            expected['users']['first']['email'] = 'updated@example.com'
            auth.set_email(root / 'secrets', root / 'users', username='first', email='updated@example.com')
            auth.bootstrap(root / 'secrets', root / 'users')
            self.assertEqual(json.loads(path.read_text()), expected)
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                auth.set_email(root / 'secrets', root / 'users', username='first', email='Other@example.com')
            self.assertEqual(path.read_bytes(), before)

    def test_account_creation_refuses_collisions_and_invalid_names_without_writing(self):
        auth = load()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth.bootstrap(root / 'secrets', root / 'users')
            seed(auth, root)
            path = root / 'users/users.yml'
            before = path.read_bytes()
            for username in ('first', '../other', 'Other', '', 'a' * 33):
                with self.subTest(username=username), self.assertRaises(ValueError):
                    auth.set_password(root / 'secrets', root / 'users', 'fixture-new-password',
                                      username=username, create=True, email='new@example.com')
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
            self.assertEqual(json.loads((root / 'users/users.yml').read_text()), {'users': {}})

    def test_password_change_is_silent_persistent_and_private(self):
        auth = load()
        self.assertTrue(hasattr(auth, 'set_password'), 'password provisioning not implemented')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth.bootstrap(root / 'secrets', root / 'users')
            seed(auth, root)
            auth.set_password(root / 'secrets', root / 'users', 'fixture-long-password', username='first')
            first = (root / 'users/users.yml').read_bytes()
            auth.bootstrap(root / 'secrets', root / 'users')
            self.assertEqual(first, (root / 'users/users.yml').read_bytes())
            data = json.loads(first)
            self.assertTrue(auth.PasswordHasher().verify(data['users']['first']['password'], 'fixture-long-password'))
            self.assertNotIn(b'fixture-long-password', first)
            self.assertEqual((root / 'users/users.yml').stat().st_mode & 0o777, 0o600)
            with self.assertRaises(ValueError):
                auth.set_password(root / 'secrets', root / 'users', 'short', username='first')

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
            code = 'import sys; from auth import password_prompt; password_prompt(sys.argv[1],sys.argv[2],username="first",create=True,email="first@example.com")'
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
                self.assertTrue(auth.PasswordHasher().verify(data['users']['first']['password'], password))
            finally:
                os.close(fd)


if __name__ == '__main__':
    unittest.main()
