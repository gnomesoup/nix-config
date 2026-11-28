"""Offline contract tests; never use a real home, mailbox, or HTTP endpoint."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TARGET = Path(os.environ.get('CARVED_WATCH_SOURCE', Path(__file__).with_name('watch.py')))


def product(number):
    return {'id': number, 'name': f'Slice {number}', 'price': '$60.00',
            'url': f'https://www.carved.com/products/iphone-18-pro-wood-{number}',
            'image': 'https://example.invalid/image'}


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.env = patch.dict(os.environ, {'HOME': str(self.home),
                                         'HERMES_HOME': str(self.home / '.hermes')})
        self.env.start()
        self.addCleanup(self.env.stop)
        spec = importlib.util.spec_from_file_location('watch', TARGET)
        self.watch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.watch)
        self.watch.STATE.parent.mkdir(parents=True)
        self.original = {'recipient': 'existing@example.invalid',
                         'baseline_at': 'unchanged', 'collections': {
                             slug: {'high_water_id': 100,
                                    'seen': {'100': product(100)}}
                             for slug in self.watch.COLLECTIONS}}
        self.watch.STATE.write_text(json.dumps(self.original))
        self.before = self.watch.STATE.read_bytes()
        self.pages = {slug: [product(100)] for slug in self.watch.COLLECTIONS}
        self.pages[next(iter(self.pages))] = [product(101), product(100)]
        self.fetch = patch.object(self.watch, 'fetch', side_effect=lambda s: self.pages[s])
        self.fetch_mock = self.fetch.start()
        self.addCleanup(self.fetch.stop)
        self.network = patch.object(self.watch, 'urlopen', side_effect=AssertionError('HTTP'))
        self.network.start()
        self.addCleanup(self.network.stop)
        self.mail = patch.object(self.watch.subprocess, 'run')
        self.send = self.mail.start()
        self.addCleanup(self.mail.stop)
        self.send.return_value = subprocess.CompletedProcess([], 0, stdout=json.dumps({
            'envelopes': [{'subject': 'Carved: 1 new iPhone 18 Pro slices',
                           'to': [{'email': self.original['recipient']}]}]}))
        self.stdout, self.stderr = io.StringIO(), io.StringIO()
        for stream, target in [(self.stdout, 'stdout'), (self.stderr, 'stderr')]:
            cm = contextlib.redirect_stdout(stream) if target == 'stdout' else contextlib.redirect_stderr(stream)
            cm.__enter__()
            self.addCleanup(cm.__exit__, None, None, None)

    def accepted(self):
        state = json.loads(self.watch.STATE.read_text())
        self.assertIn('last_alert_at', state)
        self.assertEqual(state['recipient'], self.original['recipient'])
        self.assertIn('101', state['collections'][next(iter(self.pages))]['seen'])
        return state

    def test_smtp_accepted_imap_exception_never_replays(self):
        self.send.side_effect = [subprocess.CompletedProcess([], 0),
                                 subprocess.TimeoutExpired('private details', 35)]
        try:
            self.watch.run()
        except subprocess.TimeoutExpired:
            pass  # Original implementation must fail on persisted-state assertion.
        self.accepted()
        self.send.reset_mock()
        self.watch.run()
        self.send.assert_not_called()

    def test_missing_baseline_refuses_before_fetch(self):
        self.watch.STATE.unlink()
        with self.assertRaisesRegex(RuntimeError, 'Missing baseline'):
            self.watch.run()
        self.fetch_mock.assert_not_called()
        self.send.assert_not_called()
        self.assertFalse(self.watch.STATE.exists())

    def test_baseline_reset_refused(self):
        with self.assertRaisesRegex(RuntimeError, 'refusing to reset'):
            self.watch.run(baseline=True)
        self.assertEqual(self.watch.STATE.read_bytes(), self.before)
        self.send.assert_not_called()

    def test_failed_collection_preserves_exact_state(self):
        for failing in self.watch.COLLECTIONS:
            with self.subTest(failing=failing):
                self.fetch_mock.side_effect = lambda s: (_ for _ in ()).throw(
                    RuntimeError('fetch failed')) if s == failing else self.pages[s]
                with self.assertRaises(RuntimeError):
                    self.watch.run()
                self.assertEqual(self.watch.STATE.read_bytes(), self.before)
                self.send.assert_not_called()

    def test_no_change_is_quiet(self):
        self.pages = {s: [product(100)] for s in self.watch.COLLECTIONS}
        self.watch.run()
        self.send.assert_not_called()
        self.assertEqual(self.stdout.getvalue(), '')

    def test_alert_once_then_no_duplicate(self):
        self.watch.run()
        self.accepted()
        command = self.send.call_args_list[0].args[0]
        self.assertEqual(command[:6], ['himalaya', '--account', 'proton', 'message', 'compose', '--from'])
        self.assertIn(self.original['recipient'], command)
        self.assertIn('--no-save', command)
        self.assertIn('--send', command)
        self.send.reset_mock()
        self.watch.run()
        self.send.assert_not_called()

    def test_smtp_failure_preserves_exact_state(self):
        self.send.side_effect = subprocess.CalledProcessError(1, 'smtp', output='secret')
        with self.assertRaises(subprocess.CalledProcessError):
            self.watch.run()
        self.assertEqual(self.watch.STATE.read_bytes(), self.before)
        self.assertNotIn('secret', self.stderr.getvalue())

    def test_unverified_acceptance_keeps_state(self):
        for result in [subprocess.CalledProcessError(1, 'imap', output='secret'),
                       subprocess.TimeoutExpired('imap', 35),
                       subprocess.CompletedProcess([], 0, stdout='not json'),
                       subprocess.CompletedProcess([], 0, stdout='{"envelopes": []}'),
                       subprocess.CompletedProcess([], 0, stdout='{"envelopes": null}'),
                       subprocess.CompletedProcess([], 0, stdout='{"envelopes": [null]}')]:
            with self.subTest(result=type(result).__name__):
                self.watch.STATE.write_bytes(self.before)
                self.send.side_effect = [subprocess.CompletedProcess([], 0), result]
                self.watch.run()
                self.assertIn('verification_warning', self.accepted())
                self.send.reset_mock()
                self.watch.run()
                self.send.assert_not_called()
        self.assertNotIn('secret', self.stderr.getvalue())

    def test_parser_and_candidates(self):
        parser = self.watch.Cards()
        parser.feed('<a class="product-item-link" href="/products/iphone-18-pro-wood-99">'
                    '<img alt="Wood &amp; resin" src="x?width=100&amp;y=1">'
                    '$60.00 $70.00</a><a href="/ignored-200">$1.00</a>')
        self.assertEqual(parser.cards[0]['id'], 99)
        self.assertEqual(parser.cards[0]['name'], 'Wood & resin')
        self.assertEqual(parser.cards[0]['image'], 'x?width=600&y=1')
        self.assertEqual(parser.cards[0]['price'], '$60.00')
        self.assertEqual([p['id'] for p in self.watch.candidates(
            [product(90), product(100), product(80), product(101)],
            {'seen': {'100': {}}, 'high_water_id': 100})], [90, 101])

    def test_installed_launcher_is_isolated(self):
        launcher = os.environ.get('CARVED_WATCH_LAUNCHER')
        if not launcher:
            self.skipTest('installed launcher tested by derivation')
        # --help exercises wrapper/Python without fetching or sending.
        result = subprocess.Popen([launcher, '--help'], env={
            'HOME': str(self.home), 'HERMES_HOME': str(self.home / 'empty'),
            'PATH': ''}, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        stdout, stderr = result.communicate(timeout=10)
        self.assertEqual(result.returncode, 0, stderr)
        self.assertIn(b'--baseline', stdout)
        self.assertFalse((self.home / 'empty').exists())

    def test_two_processes_share_exclusive_lock(self):
        # Child processes use real flock and temp state, but fake all I/O.
        code = '''
import importlib.util, json, sys, time
from pathlib import Path
from types import SimpleNamespace
spec = importlib.util.spec_from_file_location('watch', sys.argv[1])
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)
pages = json.loads(sys.argv[2])
w.urlopen = lambda *a, **k: (_ for _ in ()).throw(AssertionError('HTTP'))
def fetch(slug):
    time.sleep(0.05)
    return pages[slug]
def mail(args, **kwargs):
    if 'compose' in args:
        with Path(sys.argv[3]).open('a') as log:
            log.write('accepted\\n')
    return SimpleNamespace(stdout='{"envelopes": []}')
w.fetch = fetch
w.subprocess.run = mail
w.run()
'''
        log = self.home / 'mail-count'
        children = [subprocess.Popen(
            [sys.executable, '-c', code, str(TARGET), json.dumps(self.pages), str(log)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
        try:
            for child in children:
                _, stderr = child.communicate(timeout=10)
                self.assertEqual(child.returncode, 0, stderr)
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        self.assertEqual(log.read_text(), 'accepted\n')
        self.accepted()


if __name__ == '__main__':
    unittest.main()
