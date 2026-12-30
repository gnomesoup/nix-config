from datetime import datetime, timedelta
import importlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call
from zoneinfo import ZoneInfo


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.worker = importlib.import_module('inbox_worker')
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = self.worker.State(Path(self.tmp.name) / 'state.json')
        self.mail = Mock()
        self.effects = Mock()
        self.triage = Mock()
        self.mail.envelopes.return_value = {'mid:old': {'id': '1'}}
        self.triage.parse.return_value = {
            'sender': 'michael@mmjo.com', 'subject': 'A subject', 'body': 'Some text',
            'authored': 'Some text', 'attachments': [], 'capture_complete': True,
            'forwarded': False,
        }
        self.triage.classify.return_value = {'outcome': 'log', 'summary': 'A summary', 'action': ''}
        self.effects.log.return_value = 'https://silverbullet.example/Inbox/Email/example'
        self.now = datetime(2026, 12, 29, 21, 0, tzinfo=ZoneInfo('America/New_York'))

    def arrive(self):
        self.poll()
        self.mail.envelopes.return_value['mid:new'] = {'id': '2', 'message-id': 'new'}

    def poll(self):
        self.worker.poll(self.state, self.mail, self.triage, self.effects,
                         now=lambda: self.now - timedelta(minutes=15))

    def test_baseline_and_unchanged_call_no_model_or_effects(self):
        self.poll()
        self.poll()
        self.triage.classify.assert_not_called()
        self.effects.log.assert_not_called()

    def test_sender_claim_is_logged_but_stays_unread_for_review(self):
        self.arrive()
        self.poll()
        self.assertEqual(self.triage.classify.call_args.args[1], False)
        self.assertEqual(self.effects.log.call_args.args[0]['status'], 'pending')
        self.effects.mark_seen.assert_not_called()

    def test_flag_failure_retries_only_flag(self):
        self.arrive()
        self.triage.parse.return_value['sender'] = 'outside@example.test'
        self.effects.mark_seen.side_effect = [RuntimeError(), None]
        with self.assertRaises(RuntimeError):
            self.poll()
        self.poll()
        self.triage.classify.assert_called_once()
        self.effects.log.assert_called_once()
        self.assertEqual(self.effects.mark_seen.call_args_list,
                         [call('inbox', '2', expected_identity='mid:new')] * 2)

    def test_third_party_review_is_pending_and_unread(self):
        self.arrive()
        self.triage.parse.return_value['sender'] = 'outside@example.test'
        self.triage.classify.return_value['outcome'] = 'review'
        self.poll()
        self.assertEqual(self.state.load()['records'][self.worker.identity('mid:new')]['stage'], 'pending')
        self.effects.mark_seen.assert_not_called()

    def test_retries_rotate_without_starving_new_arrivals(self):
        self.poll()
        state = self.state.load()
        for index in range(7):
            name = f'mid:retry-{index}'
            self.mail.envelopes.return_value[name] = {'id': str(index + 2)}
            state['records'][self.worker.identity(name)] = {'stage': 'classify', 'status': 'failed'}
        self.state.save(state)
        self.mail.envelopes.return_value['mid:new'] = {'id': '51'}
        self.mail.read_raw.side_effect = RuntimeError('unavailable')
        with self.assertRaises(RuntimeError):
            self.poll()
        self.assertIn(call('51'), self.mail.read_raw.call_args_list)
        first = set(self.mail.read_raw.call_args_list[i].args[0]
                    for i in range(len(self.mail.read_raw.call_args_list)))
        self.mail.read_raw.reset_mock()
        with self.assertRaises(RuntimeError):
            self.poll()
        self.assertTrue({c.args[0] for c in self.mail.read_raw.call_args_list} - first)

    def test_digest_validation_failure_is_not_a_send_attempt(self):
        self.arrive()
        self.poll()
        self.effects.sent_digest.return_value = False
        self.effects.validate_digest.side_effect = ValueError('invalid body')
        with self.assertRaises(ValueError):
            self.worker.digest(self.state, self.effects, self.now)
        self.assertEqual(self.state.load()['digests'], {})
        self.effects.send_digest.assert_not_called()

    def test_digest_reports_outcome_completed_after_prior_digest(self):
        self.arrive()
        self.poll()
        s = self.state.load()
        r = s['records'][self.worker.identity('mid:new')]
        r['at'] = (self.now - timedelta(days=2)).isoformat()
        r['updated'] = (self.now - timedelta(minutes=1)).isoformat()
        r['status'] = 'completed'
        s['digests']['2026-12-28'] = 'done'
        self.state.save(s)
        self.effects.sent_digest.side_effect = [False, True]
        self.worker.digest(self.state, self.effects, self.now)
        self.assertIn('[completed]', self.effects.send_digest.call_args.args[1])

    def test_digest_omits_rejected_entry_and_still_sends(self):
        self.arrive()
        self.poll()
        self.effects.sent_digest.side_effect = [False, True]

        def reject(subject, body):
            if 'A subject' in body:
                raise RuntimeError('credential-like content')

        self.effects.validate_digest.side_effect = reject
        self.worker.digest(self.state, self.effects, self.now)
        body = self.effects.send_digest.call_args.args[1]
        self.assertNotIn('A subject', body)
        self.assertIn('1 entry', body)

    def test_digest_rejects_credential_pattern_across_entries(self):
        from effects import validate_digest

        self.arrive()
        self.poll()
        state = self.state.load()
        record = state['records'][self.worker.identity('mid:new')]
        record.update(summary='Reset password:', detail='', link='')
        state['records'][self.worker.identity('mid:second')] = dict(
            record, subject='Second notice', summary='Ordinary update.')
        self.state.save(state)
        self.effects.validate_digest.side_effect = validate_digest
        self.effects.sent_digest.side_effect = [False, True]
        self.worker.digest(self.state, self.effects, self.now)
        body = self.effects.send_digest.call_args.args[1]
        self.assertIn('Second notice', body)
        self.assertIn('1 entry omitted', body)
        self.assertNotIn('Reset password:', body)
        validate_digest(self.effects.send_digest.call_args.args[0], body)

    def test_archive_retry_counts_verified_move_even_if_note_fails(self):
        self.arrive()
        state = self.state.load()
        key = self.worker.identity('mid:new')
        old = (self.now - timedelta(days=2)).isoformat()
        state['records'][key] = dict(stage='archiving', route='spam', status='failed',
                                     source_id='2', message_id='new', at=old, updated=old)
        state['digests']['2026-12-28'] = 'done'
        self.state.save(state)
        self.effects.archive.return_value = '47'
        self.effects.log.side_effect = RuntimeError('Unavailable')
        with self.assertRaises(RuntimeError):
            self.poll()
        self.effects.sent_digest.side_effect = [False, True]
        self.worker.digest(self.state, self.effects, self.now)
        self.assertIn('Clearly spam moved to Archive: 1', self.effects.send_digest.call_args.args[1])

    def test_digest_has_pending_and_does_not_resend(self):
        self.arrive()
        self.poll()
        self.effects.sent_digest.side_effect = [False, True]
        self.worker.digest(self.state, self.effects, self.now)
        self.worker.digest(self.state, self.effects, self.now)
        self.effects.send_digest.assert_called_once()
        self.assertIn('pending', self.effects.send_digest.call_args.args[1])
        self.assertIn('A subject', self.effects.send_digest.call_args.args[1])

    def test_ambiguous_delivery_is_not_resent(self):
        self.arrive()
        self.poll()
        self.effects.sent_digest.return_value = False
        self.effects.send_digest.side_effect = RuntimeError()
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                self.worker.digest(self.state, self.effects, self.now)
        self.effects.send_digest.assert_called_once()

    def test_smtp_acceptance_does_not_fail_on_delayed_sent_sync(self):
        self.arrive()
        self.poll()
        self.effects.sent_digest.return_value = False
        self.worker.digest(self.state, self.effects, self.now)
        self.assertEqual(self.state.load()['digests']['2026-12-29'], 'accepted')
        self.effects.sent_digest.return_value = True
        self.worker.digest(self.state, self.effects, self.now)
        self.assertEqual(self.state.load()['digests']['2026-12-29'], 'done')
        self.effects.send_digest.assert_called_once()

    def test_bad_state_never_becomes_a_new_baseline(self):
        self.state.path.write_text('{not valid')
        with self.assertRaises(ValueError):
            self.poll()
        self.triage.classify.assert_not_called()

    def test_poll_reconciles_prior_digest_without_sending(self):
        self.poll()
        state = self.state.load()
        state['digests']['2026-12-28'] = 'sending'
        self.state.save(state)
        self.effects.sent_digest.return_value = True
        self.poll()
        self.effects.sent_digest.assert_called_once_with('Inigo inbox digest — 2026-12-28')
        self.effects.send_digest.assert_not_called()
        self.assertEqual(self.state.load()['digests']['2026-12-28'], 'done')
