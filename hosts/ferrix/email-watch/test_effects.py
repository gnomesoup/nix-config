"""Synthetic effects canaries. Neither installed CLI is invoked by these tests."""
import datetime as dt
from email import policy
from email.parser import BytesParser
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


FAKE_SB = r'''
import hashlib, json, os, pathlib, sys
assert sys.argv[1:3] == ['personal', 'fs']
op, name, *args = sys.argv[3:]
root = pathlib.Path(os.environ['EFFECTS_FIXTURE'])
p = root / name
with (root / 'calls').open('a') as f:
    f.write(f'{op} {name}\n')
def revision():
    return '"' + hashlib.sha256(p.read_bytes()).hexdigest() + '"'
if op in ('read', 'stat') and not p.is_file():
    sys.exit(3)
if op == 'stat':
    assert '--json' in args
    print(json.dumps({'revision': revision()}))
elif op == 'read':
    assert '--max-bytes' in args
    sys.stdout.buffer.write(p.read_bytes())
elif op == 'write':
    data = sys.stdin.buffer.read()
    assert '--file' in args and args[args.index('--file') + 1] == '-'
    assert '--max-bytes' in args
    trip = root / 'trip'
    if name.startswith('Journal/') and trip.exists():
        if trip.read_text() == 'conflict':
            p.write_bytes(p.read_bytes() + b'External edit\n')
            sys.exit(5)
        sys.exit(8)
    if '--create' in args:
        if p.exists():
            sys.exit(5)
    else:
        assert '--if-match' in args
        if not p.exists() or args[args.index('--if-match') + 1] != revision():
            sys.exit(5)
    p.parent.mkdir(parents=True, exist_ok=True)
    if name.startswith('assets/') and (root / 'block-asset').exists():
        sys.exit(8)
    p.write_bytes(data)
    if name.startswith('assets/') and (root / 'corrupt').exists():
        p.write_bytes(b'!' * len(data))
else:
    raise AssertionError(op)
'''


class Fixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        # Never fall through to the real executables, even for a misspelled command.
        self.enterContext(patch.dict(os.environ, {
            'PATH': str(self.root), 'EFFECTS_FIXTURE': str(self.root),
        }))

    def executable(self, name, source):
        target = self.root / name
        target.write_text(f'#!{sys.executable}\n{source}')
        target.chmod(0o700)


class SilverBulletTests(Fixture):
    def setUp(self):
        super().setUp()
        self.executable('inigo-sb', FAKE_SB)
        self.record = dict(key='a' * 64, sender='Tester', subject='Synthetic',
                           summary='Sample', status='logged', detail='Fixture')
        self.capture = dict(body='```\n```space-lua\nerror("canary")\n```\n[[Other]]',
                            attachments=[('../../one.pdf', b'\x00\xffcanary')],
                            capture_complete=False)

    def test_verified_capture_retry_is_idempotent(self):
        import effects
        with patch.object(effects, '_journal_date', return_value=dt.date(2030, 1, 1)):
            link = effects.log(self.record, capture=self.capture)
        self.assertEqual(link, 'https://silverbullet.tailbb897.ts.net/Inbox/Email/' + self.record['key'])
        note, = self.root.glob('Inbox/Email/*.md')
        asset, = self.root.glob('assets/email/**/*.*')
        journal, = self.root.glob('Journal/*.md')
        self.assertEqual(asset.read_bytes(), b'\x00\xffcanary')
        self.assertIn(('/' + asset.relative_to(self.root).as_posix()).encode(), note.read_bytes())
        self.assertNotIn(b'\n```space-lua', note.read_bytes())
        self.assertIn(b'Capture incomplete', note.read_bytes())
        self.assertIn(b'[[Inbox/Email/', journal.read_bytes())
        self.assertIn(b'/assets/email/', journal.read_bytes())
        first = (self.root / 'calls').read_text().count('write ')
        with patch.object(effects, '_journal_date', return_value=dt.date(2030, 1, 2)):
            self.assertEqual(effects.log(self.record, capture=self.capture), link)
        self.assertEqual((self.root / 'calls').read_text().count('write '), first)

    def test_no_overwrite_on_note_conflict(self):
        import effects
        p = self.root / 'Inbox' / 'Email' / (self.record['key'] + '.md')
        p.parent.mkdir(parents=True)
        p.write_text('Unrelated information')
        with self.assertRaises(effects.EffectError):
            effects.log(self.record, capture=self.capture)
        self.assertEqual(p.read_text(), 'Unrelated information')
        self.assertNotIn('write ', (self.root / 'calls').read_text())

    def test_journal_conflict_does_not_remove_unrelated_edit(self):
        import effects
        journal = self.root / 'Journal' / '2030-01-01.md'
        journal.parent.mkdir()
        journal.write_bytes(b'Unrelated\r\n')
        trip = self.root / 'trip'
        trip.write_text('conflict')
        with patch.object(effects, '_journal_date', return_value=dt.date(2030, 1, 1)):
            with self.assertRaises(effects.EffectError):
                effects.log(self.record)
        trip.unlink()
        with patch.object(effects, '_journal_date', return_value=dt.date(2030, 1, 2)):
            effects.log(self.record)
        self.assertTrue(journal.read_bytes().startswith(b'Unrelated\r\nExternal edit\n'))
        self.assertFalse((journal.parent / '2030-01-02.md').exists())
        self.assertEqual((self.root / 'calls').read_text().count('write Inbox/'), 1)

    def test_corrupt_readback_never_completes_capture(self):
        import effects
        (self.root / 'corrupt').touch()
        with self.assertRaises(effects.EffectError):
            effects.log(self.record, capture=self.capture)
        self.assertFalse(list(self.root.glob('Journal/*.md')))

    def test_retry_cannot_substitute_missing_attachment_bytes(self):
        import effects
        block = self.root / 'block-asset'
        block.touch()
        with self.assertRaises(effects.Uncertain):
            effects.log(self.record, capture=self.capture)
        block.unlink()
        changed = dict(self.capture, attachments=[('../../one.pdf', b'substitute')])
        with self.assertRaises(effects.Conflict):
            effects.log(self.record, capture=changed)
        self.assertFalse(list(self.root.glob('assets/email/**/*.*')))
        effects.log(self.record, capture=self.capture)

    def test_preflight_rejects_secrets_and_oversize_without_commands(self):
        import effects
        invalid = [dict(self.capture, body='Authorization: Bearer synthetic-secret'),
                   dict(self.capture, attachments=[('x.pdf', b'x' * (effects.MAX_ATTACHMENT_BYTES + 1))])]
        for index, capture in enumerate(invalid):
            with self.subTest(index=index):
                with self.assertRaises(effects.EffectError):
                    effects.log(self.record, capture=capture)
        self.assertFalse((self.root / 'calls').exists())


RAW_MIME = b'Subject: synthetic\r\n\r\nMIME canary\r\n'

FAKE_MAIL = f'RAW_MIME = {RAW_MIME!r}\n' + r'''
import json, os, pathlib, sys, time
assert sys.argv[1:5] == ['--account', 'proton', '--log-level', 'off']
raw = sys.argv[5:6] == ['message'] and sys.argv[6:7] == ['read']
op, sub, *args = sys.argv[5:] if raw else sys.argv[6:]
assert raw or sys.argv[5] == '--json'
root = pathlib.Path(os.environ['EFFECTS_FIXTURE'])
file = root / 'mail.json'
state = json.loads(file.read_bytes())
with (root / 'mail-calls').open('a') as f:
    f.write(f'{op} {sub}\n')
def opt(flag):
    return args[args.index(flag) + 1]
def save():
    file.write_text(json.dumps(state))
if op == 'envelope' and sub in ('list', 'search'):
    assert opt('--backend') == 'imap'
    page, n = int(opt('--page')), int(opt('--page-size'))
    mailbox = opt('--mailbox')
    box = state[mailbox]
    if mailbox == 'sent':
        assert sub == 'search' and args[-2] == '--'
        assert args[-1].startswith('subject ')
        subject = json.loads(args[-1][len('subject '):])
        box = [row for row in box if subject.casefold() in row['subject'].casefold()]
    else:
        assert sub == 'list'
    rows = box[(page - 1) * n:page * n]
    if state.get('repeat'):
        rows = box[:n]
    if state.get('short'):
        rows = box[page - 1:page]
    print(json.dumps({'queued': int(page == state.get('queued_page')), 'envelopes': rows}))
elif (op, sub) == ('flag', 'add'):
    assert opt('--backend') == 'imap' and opt('--flag') == 'seen'
    assert args[-2] == '--'
    row, = [r for r in state[opt('--mailbox')] if r['id'] == args[-1]]
    row['flags'] = [{'raw': '\\Seen', 'iana': 'seen'}]
    if state.get('replace_on_flag'):
        row['message-id'] = '<unrelated@example.invalid>'
    save()
elif (op, sub) == ('message', 'move'):
    assert opt('--backend') == 'imap' and opt('--from') == 'inbox' and opt('--to') == 'archive'
    assert args[-2] == '--'
    row, = [r for r in state['inbox'] if r['id'] == args[-1]]
    state['inbox'].remove(row)
    state['archive'].insert(0, dict(row, id='212'))
    save()
    if state.get('move_error'):
        print('private diagnostics synthetic canary', file=sys.stderr)
        sys.exit(1)
elif (op, sub) == ('message', 'read'):
    assert opt('--backend') == 'imap' and '--raw' in args and '--seen' not in args
    assert args[-2] == '--'
    sys.stdout.buffer.write(RAW_MIME + (
        b'replaced' if state.get('replace_raw_on_flag') and state['inbox'][0]['flags'] else b''))
elif (op, sub) == ('message', 'send'):
    assert opt('--backend') == 'smtp' and '--no-save' in args
    (root / 'smtp-copy').write_bytes(sys.stdin.buffer.read())
    if state.get('send_timeout'):
        print('private diagnostics synthetic canary', file=sys.stderr, flush=True)
        time.sleep(30)
else:
    raise AssertionError((op, sub))
'''


class MailTests(Fixture):
    mid = '<canary@example.invalid>'

    def setUp(self):
        super().setUp()
        self.executable('himalaya', FAKE_MAIL)

    def state(self, **kwargs):
        fixture = dict(inbox=[self.row('12', self.mid)], archive=[], sent=[])
        (self.root / 'mail.json').write_text(json.dumps(fixture | kwargs))

    @staticmethod
    def row(uid, mid=None, **kwargs):
        return {'id': uid, 'message-id': mid, 'flags': [], 'subject': '', 'to': []} | kwargs

    def calls(self):
        return (self.root / 'mail-calls').read_text().splitlines()

    def test_mark_seen_accepts_seen_readback_on_same_uid_and_identity(self):
        import effects
        self.state(inbox=[self.row('12', f' {self.mid}\t')])
        effects.mark_seen('inbox', '12', expected_identity='mid:' + self.mid)
        effects.mark_seen('inbox', '12', expected_identity='mid:' + self.mid)
        self.assertEqual(self.calls().count('flag add'), 1)

    def test_mark_seen_requires_keyword_only_identity(self):
        import effects
        self.state()
        with self.assertRaises(TypeError):
            effects.mark_seen('inbox', '12')
        with self.assertRaises(TypeError):
            effects.mark_seen('inbox', '12', 'mid:' + self.mid)
        self.assertFalse((self.root / 'mail-calls').exists())

    def test_mark_seen_rejects_malformed_identity_before_commands(self):
        import effects
        self.state()
        for identity in (None, self.mid, 'mid:', 'mid: ' + self.mid, 'mid:<bad\nmid>',
                         'raw:deadbeef', 'raw:' + 'z' * 64):
            with self.subTest(identity=identity), self.assertRaises(effects.EffectError):
                effects.mark_seen('inbox', '12', expected_identity=identity)
        self.assertFalse((self.root / 'mail-calls').exists())

    def test_mark_seen_refuses_reused_archive_uid_even_if_already_seen(self):
        import effects
        for flags in ([], [{'raw': '\\Seen', 'iana': 'seen'}]):
            self.state(archive=[self.row('212', '<other@example.invalid>', flags=flags)])
            with self.subTest(flags=flags), self.assertRaises(effects.Conflict):
                effects.mark_seen('archive', '212', expected_identity='mid:' + self.mid)
        self.assertNotIn('flag add', self.calls())

    def test_mark_seen_rejects_identity_replacement(self):
        import effects
        self.state(replace_on_flag=True)
        with self.assertRaises(effects.Uncertain):
            effects.mark_seen('inbox', '12', expected_identity='mid:' + self.mid)
        self.assertEqual(self.calls().count('flag add'), 1)

    def test_mark_seen_compares_raw_identity_when_message_id_missing(self):
        import effects
        self.state(inbox=[self.row('12', ' \t')])
        effects.mark_seen('inbox', '12', expected_identity='raw:' + sha256(RAW_MIME).hexdigest())
        self.assertEqual(self.calls().count('message read'), 2)

    def test_mark_seen_rejects_wrong_raw_hash_without_flagging(self):
        import effects
        self.state(inbox=[self.row('12')])
        with self.assertRaises(effects.Conflict):
            effects.mark_seen('inbox', '12', expected_identity='raw:' + '0' * 64)
        self.assertEqual(self.calls().count('message read'), 1)
        self.assertNotIn('flag add', self.calls())

    def test_mark_seen_rechecks_raw_hash_after_flagging(self):
        import effects
        self.state(inbox=[self.row('12')], replace_raw_on_flag=True)
        with self.assertRaises(effects.Uncertain):
            effects.mark_seen('inbox', '12', expected_identity='raw:' + sha256(RAW_MIME).hexdigest())
        self.assertEqual(self.calls().count('message read'), 2)
        self.assertEqual(self.calls().count('flag add'), 1)

    def test_archive_reconciles_failed_move_to_unique_new_uid(self):
        import effects
        self.state(move_error=True)
        self.assertEqual(effects.archive('12', self.mid), '212')
        self.assertEqual(effects.archive('12', self.mid), '212')
        self.assertEqual(self.calls().count('message move'), 1)

    def test_archive_does_not_move_into_existing_copy_or_move_stale_uid(self):
        import effects
        for fixtures in [{'archive': [self.row('212', self.mid)]},
                         {'inbox': [self.row('12', '<other@example.invalid>')]},
                         {'inbox': [self.row('12', self.mid), self.row('13', self.mid)]}]:
            with self.subTest(fixtures=fixtures):
                self.state(**fixtures)
                with self.assertRaises(effects.Conflict):
                    effects.archive('12', self.mid)
        self.assertNotIn('message move', self.calls())

    def test_sent_matches_exact_subject_and_single_recipient_through_empty_page(self):
        import effects
        subject = 'Canary digest — "test" \\ or (flag seen)'
        wrong_email = self.row('7', subject=subject, to=[{'email': 'test@example.invalid'}])
        target = [{'email': 'michael@mmjo.com', 'name': 'Mail Canary'}]
        wrong_subject = self.row('8', subject=subject + ' suffix', to=target)
        exact = self.row('9', subject=subject, to=target)
        extra_recipient = self.row('10', subject=subject, to=target + wrong_email['to'])
        self.state(sent=[wrong_email, wrong_subject, extra_recipient], short=True)
        self.assertFalse(effects.sent_digest(subject))
        self.state(sent=[wrong_email, wrong_subject, exact], short=True)
        self.assertTrue(effects.sent_digest(subject))
        self.state(sent=[exact], queued_page=2)
        with self.assertRaises(effects.EffectError):
            effects.sent_digest(subject)

    def test_sent_incomplete_scan_never_reports_absence(self):
        import effects
        self.state(sent=[self.row('7', subject='Canary 7'), self.row('8', subject='Canary 8')])
        with patch.object(effects, 'MAX_MAIL_PAGES', 2), patch.object(effects, 'PAGE_SIZE', 1):
            with self.assertRaisesRegex(effects.EffectError, 'page limit'):
                effects.sent_digest('Canary')
        self.state(sent=[self.row('7', subject='Canary 7')], repeat=True)
        with self.assertRaisesRegex(effects.EffectError, 'duplicate'):
            effects.sent_digest('Canary')

    def test_sent_search_ignores_unrelated_history_within_page_budget(self):
        import effects
        subject = 'Inigo inbox digest — 2030-01-01'
        match = self.row('99', subject=subject, to=[{'email': effects.DIGEST_TO}])
        self.state(sent=[self.row(str(uid), subject='unrelated') for uid in range(1, 20)] + [match])
        with patch.object(effects, 'MAX_MAIL_PAGES', 2), patch.object(effects, 'PAGE_SIZE', 1):
            self.assertTrue(effects.sent_digest(subject))
        self.assertEqual(self.calls(), ['envelope search'] * 2)

    def test_digest_preflight_accepts_sendable_payload_without_commands(self):
        import effects
        self.assertIsNone(effects.validate_digest('Digest — canary', 'A literal\nbody.'))
        self.assertFalse((self.root / 'mail-calls').exists())

    def test_digest_preflight_and_send_reject_same_invalid_payloads_without_commands(self):
        import effects
        for payload in [('Canary\nBcc: trap@example.invalid', 'body'),
                        ('—' * 67, 'body'), ('Canary', 'é' * (64 * 1024 + 1)),
                        ('Canary', 'password: test-value'), ('Canary', '\ud800')]:
            with self.subTest(case=payload[0][:16], body_size=len(payload[1])):
                with self.assertRaises(effects.EffectError) as preflight:
                    effects.validate_digest(*payload)
                with self.assertRaises(effects.EffectError) as send:
                    effects.send_digest(*payload)
                self.assertEqual(str(preflight.exception), str(send.exception))
        self.assertFalse((self.root / 'mail-calls').exists())

    def test_send_uses_fixed_addresses_and_literal_mime_body(self):
        import effects
        self.state()
        effects.send_digest('Digest – canary', 'one\n\nBcc: trap@example.invalid\n')
        msg = BytesParser(policy=policy.default).parsebytes((self.root / 'smtp-copy').read_bytes())
        self.assertEqual(msg['From'], 'inigo@mmjo.com')
        self.assertEqual(msg['To'], 'michael@mmjo.com')
        self.assertEqual(msg['Subject'], 'Digest – canary')
        self.assertIsNone(msg['Bcc'])
        self.assertEqual(msg.get_content().replace('\r\n', '\n'),
                         'one\n\nBcc: trap@example.invalid\n')
        with self.assertRaises(effects.EffectError):
            effects.send_digest('Canary\nBcc: trap@example.invalid', 'body')
        self.assertEqual(self.calls(), ['message send'])

    def test_send_timeout_is_uncertain_and_never_retries(self):
        import effects
        self.state(send_timeout=True)
        with patch.object(effects, 'COMMAND_TIMEOUT', 0.5):
            with self.assertRaisesRegex(effects.Uncertain, 'timed out') as failure:
                effects.send_digest('Canary digest', 'Canary')
        self.assertNotIn('private diagnostics', str(failure.exception))
        self.assertEqual(self.calls(), ['message send'])
