"""Black-box checks: isolated homes, fake local mailbox and reader, no network."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SOURCE = Path(__file__).with_name("email-watch.py")


class PollerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / "home"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.script = self.root / "email-watch.py"
        if SOURCE.exists():
            shutil.copyfile(SOURCE, self.script)
        self.fixture = self.root / "fixture.json"
        self.log = self.root / "calls.jsonl"
        self.env = dict(os.environ, HERMES_HOME=str(self.home),
                        FIXTURE=str(self.fixture), CALLS=str(self.log),
                        PATH=str(self.bin) + os.pathsep + os.environ["PATH"])
        self.write_executable(self.bin / "himalaya", '''
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
f = json.loads(Path(os.environ['FIXTURE']).read_text())
with open(os.environ['CALLS'], 'a') as out: out.write(json.dumps(args)+'\\n')
if f.get('fail'): print('SECRET ERROR', file=sys.stderr); sys.exit(1)
if 'list' in args:
    page = int(args[-1])
    print(json.dumps({'envelopes': f.get('pages', [f['messages'], []])[min(page-1, len(f.get('pages', [f['messages'], []]))-1)], 'queued': f.get('queued', 0)}))
else:
    ident = args[-1]
    print(f.get('raw', {}).get(ident, 'Message-ID: <'+ident+'>\\nContent-Type: text/plain; charset=utf-8\\n\\nHello '+ident))
''')
        self.write_executable(self.root / "email_reader.py", '''
import json, os, sys, time
from pathlib import Path
payload = json.load(sys.stdin)
Path(os.environ['CALLS']+'.reader').write_text(json.dumps(payload))
f = json.loads(Path(os.environ['FIXTURE']).read_text())
time.sleep(f.get('reader_sleep', 0))
if f.get('reader_fail'): print('SECRET READER', file=sys.stderr); sys.exit(1)
print('' if f.get('reader_empty') else 'Summary ready')
''')

    def write_executable(self, path, body):
        path.write_text('#!' + sys.executable + '\n' + body)
        path.chmod(0o700)

    def fixture_data(self, ids, **extra):
        data = {'messages': [{'id': x, 'message-id': '<'+x+'>',
                              'subject': 'Subject '+x} for x in ids]}
        data.update(extra)
        self.fixture.write_text(json.dumps(data))

    def run_poller(self):
        return subprocess.run([sys.executable, str(self.script)], env=self.env,
                              capture_output=True, text=True, timeout=20)

    def state(self):
        return json.loads((self.home / 'email-watch/state.json').read_text())

    def test_baseline_then_no_change_is_silent_without_reader(self):
        self.fixture_data(['1', '2'])
        first = self.run_poller()
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(first.stdout, '')
        self.assertEqual(len(self.state()['processed']), 2)
        self.assertFalse(Path(str(self.log)+'.reader').exists())
        self.assertEqual(self.run_poller().stdout, '')
        self.assertEqual((self.home / 'email-watch').stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.home / 'email-watch/state.json').stat().st_mode & 0o777, 0o600)

    def test_new_messages_read_bounded_batch_and_preserve_history(self):
        self.fixture_data(['old'])
        self.assertEqual(self.run_poller().returncode, 0)
        self.fixture_data([str(x) for x in range(7)])
        result = self.run_poller()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'Summary ready\n')
        payload = json.loads(Path(str(self.log)+'.reader').read_text())
        self.assertIsInstance(payload, list)
        self.assertEqual(len(payload), 5)
        self.assertEqual(payload[0]['body'], 'Hello 0\n')
        self.assertIn('mid:<old>', self.state()['processed'])
        self.assertEqual(len(self.state()['processed']), 6)
        calls = [json.loads(line) for line in self.log.read_text().splitlines()]
        reads = [call for call in calls if 'read' in call]
        self.assertEqual(reads[0], ['--account', 'proton', 'message', 'read', '--raw', '0'])
        self.assertEqual(self.run_poller().returncode, 0)
        self.assertEqual(len(self.state()['processed']), 8)

    def test_failures_are_private_and_retry_without_advancing_state(self):
        self.fixture_data(['old'])
        self.run_poller()
        original = self.state()
        for failure in ('reader_fail', 'reader_empty', 'fail'):
            with self.subTest(failure=failure):
                self.fixture_data(['new'], **{failure: True})
                result = self.run_poller()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, '')
                self.assertNotIn('SECRET', result.stderr)
                self.assertNotIn('Traceback', result.stderr)
                self.assertEqual(self.state(), original)
        self.fixture_data(['new'])
        self.assertEqual(self.run_poller().stdout, 'Summary ready\n')

    def test_html_omits_active_content_and_attachments_and_truncates(self):
        self.fixture_data([])
        self.run_poller()
        raw = ('MIME-Version: 1.0\nContent-Type: multipart/mixed; boundary=x\n\n'
               '--x\nContent-Type: text/html; charset=utf-8\n\n'
               '<script>HIDDEN</script><style>HIDDEN</style><p>Hello &amp; world</p>'
               + ('a' * 13000) + '\n--x\nContent-Type: text/plain\n'
               'Content-Disposition: attachment; filename=private.txt\n\n'
               'ATTACHMENT SECRET\n--x--\n')
        self.fixture_data(['new'], raw={'new': raw})
        self.assertEqual(self.run_poller().returncode, 0)
        message = json.loads(Path(str(self.log)+'.reader').read_text())[0]
        self.assertIn('Hello & world', message['body'])
        self.assertNotIn('HIDDEN', message['body'])
        self.assertNotIn('ATTACHMENT', message['body'])
        self.assertEqual(len(message['body']), 12000)
        self.assertTrue(message['truncated'])
        self.assertEqual(message.get('attachments_skipped'), 1)

    def test_identity_dedup_and_missing_message_id_survive_reordering(self):
        self.fixture_data([])
        self.run_poller()
        missing: dict[str, object] = {'id': '9', 'subject': 'No ID'}
        duplicate = {'id': '10', 'message-id': '<same>'}
        first = {'id': '8', 'message-id': '<same>'}
        pages = [[missing, first], [duplicate], []]
        self.fixture_data([], pages=pages, raw={'9': 'Subject: No ID\n\nNo identity header'})
        result = self.run_poller()
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(Path(str(self.log)+'.reader').read_text())
        self.assertEqual(len(payload), 2)
        self.assertEqual(len(self.state()['processed']), 2)
        # Changed IMAP ID and flags are not a new content identity.
        missing['id'] = '99'
        missing['flags'] = ['Seen']
        self.fixture_data([], pages=[[duplicate], [missing], []],
                          raw={'99': 'Subject: No ID\n\nNo identity header'})
        self.assertEqual(self.run_poller().stdout, '')
        self.assertEqual(len(self.state()['processed']), 2)

    def test_locked_run_skips_without_mailbox_access(self):
        import fcntl
        root = self.home / 'email-watch'
        root.mkdir(parents=True)
        with (root / 'lock').open('w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.fixture_data([])
            result = self.run_poller()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, '')
            self.assertFalse(self.log.exists())
            self.assertFalse((root / 'state.json').exists())

    def test_pagination_bound_and_queued_mail_fail_closed(self):
        self.fixture_data(['old'])
        self.run_poller()
        original = self.state()
        for extra in ({'queued': 1}, {'pages': [[{'id': '2', 'message-id': '<2>'}]]}):
            with self.subTest(extra=extra):
                self.fixture_data(['2'], **extra)
                result = self.run_poller()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, '')
                self.assertEqual(self.state(), original)
                self.assertFalse(Path(str(self.log)+'.reader').exists())

    def test_invalid_state_is_not_reset_or_used_as_processed_set(self):
        self.fixture_data(['old'])
        self.run_poller()
        state = self.home / 'email-watch/state.json'
        for invalid in ({'version': 9, 'processed': []},
                        {'version': 1, 'processed': 'mid:<old>'},
                        {'version': 1, 'processed': [1]}):
            with self.subTest(invalid=invalid):
                state.write_text(json.dumps(invalid))
                result = self.run_poller()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.state(), invalid)
                self.assertFalse(Path(str(self.log)+'.reader').exists())

    def test_commands_and_reader_have_deadlines_and_budget(self):
        import importlib.util
        import contextlib
        import io
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location('email_watch', SOURCE)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.__file__ = str(self.script)
        self.fixture_data(['1'])
        # Exercise a real command timeout, without waiting the production 15s.
        with patch.dict(os.environ, self.env), contextlib.redirect_stdout(io.StringIO()):
            with patch.object(module, 'COMMAND_TIMEOUT', 0.00001, create=True):
                with self.assertRaises(subprocess.TimeoutExpired):
                    module.main()
            self.assertFalse((self.home / 'email-watch/state.json').exists())
            module.main()
            self.fixture_data(['2'], reader_sleep=0.3)
            with patch.object(module, 'READER_TIMEOUT', 0.01, create=True):
                with self.assertRaises(subprocess.TimeoutExpired):
                    module.main()
            self.assertEqual(self.state()['processed'], ['mid:<1>'])
            with patch.object(module, 'RUN_BUDGET', 0, create=True):
                with self.assertRaises(subprocess.TimeoutExpired):
                    module.main()
            self.assertEqual(self.state()['processed'], ['mid:<1>'])

    def test_bad_envelope_id_cannot_seed_a_baseline_or_inject_options(self):
        for invalid in ({'message-id': '<missing-id>'},
                        {'id': '--help', 'message-id': '<bad-id>'},
                        {'id': '42', 'message-id': 7}):
            with self.subTest(invalid=invalid):
                self.fixture_data([], pages=[[invalid], []])
                result = self.run_poller()
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((self.home / 'email-watch/state.json').exists())
                calls = [json.loads(line) for line in self.log.read_text().splitlines()]
                self.assertFalse(any('read' in call for call in calls))

    def test_nix_style_symlink_keeps_reader_in_invoked_directory(self):
        # Hermes home files are individual store symlinks, not a shared package.
        self.script.unlink()
        self.script.symlink_to(SOURCE)
        self.fixture_data([])
        self.assertEqual(self.run_poller().returncode, 0)
        self.fixture_data(['7'])
        result = self.run_poller()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'Summary ready\n')


if __name__ == '__main__':
    unittest.main()
