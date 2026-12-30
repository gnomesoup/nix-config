"""Ferrix inbox coordinator. Mail data and inference output never execute commands."""
import argparse
from datetime import datetime, timedelta
import fcntl
import hashlib
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import json
import os
from pathlib import Path
import sys
import tempfile
from zoneinfo import ZoneInfo


SENDERS = frozenset(('michael@mmjo.com', 'angela@mmjo.com'))
ZONE = ZoneInfo('America/New_York')
BATCH = 5


def verify_sender(message, envelope):
    # Raw headers from Bridge are not a trusted authentication verdict. No
    # verified identity feed is configured; do not infer one from From or DKIM.
    return False


class State:
    def __init__(self, path):
        self.path = path

    def load(self):
        try:
            state = json.loads(self.path.read_text())
        except FileNotFoundError:
            return None
        if (not isinstance(state, dict) or state.get('version') != 1
                or not all(isinstance(state.get(key), dict) for key in ('records', 'digests'))):
            raise ValueError('invalid state')
        return state

    def save(self, state):
        fd, temporary = tempfile.mkstemp(prefix='.inbox-', dir=self.path.parent)
        try:
            with os.fdopen(fd, 'w') as output:
                json.dump(state, output, ensure_ascii=True)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, self.path)
            fd = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            Path(temporary).unlink(missing_ok=True)


def identity(key):
    return hashlib.sha256(key.encode()).hexdigest()


def now_eastern():
    return datetime.now(ZONE)


def clip(value, limit):
    return ' '.join(value.split())[:limit]


def poll(store, mail, triage, effects, *, verify=verify_sender, now=now_eastern):
    current = mail.envelopes()
    state = store.load()
    if state is None:
        store.save({'version': 1, 'records': {identity(k): {'stage': 'baseline'} for k in current},
                    'digests': {}})
        return
    digests = state['digests']
    outstanding = [day for day, status in digests.items() if status in ('sending', 'accepted')]
    for day in sorted(outstanding, reverse=True)[:1]:
        try:
            verified = effects.sent_digest(f'Inigo inbox digest — {day}')
        except RuntimeError:
            print('Inbox could not reconcile a prior digest in Sent.', file=sys.stderr)
        else:
            if verified:
                digests[day] = 'done'
                store.save(state)
    records = state['records']
    available = {identity(k): (k, v) for k, v in current.items()}
    fresh = [k for k in reversed(available) if k not in records]
    retries = sorted((k for k, r in records.items()
                      if r['stage'] not in ('baseline', 'done', 'pending')
                      and (k in available or r['stage'] in ('archiving', 'flag'))),
                     key=lambda k: records[k].get('last_attempt', ''))
    # Reserve slots for both queues so failures cannot starve new mail or retries.
    candidates = [*fresh[:2], *retries[:BATCH - min(2, len(fresh))], *fresh[2:]][:BATCH]
    failed = False
    for key in candidates:
        original_key, envelope = available.get(key, (None, None))
        attempt = now().isoformat()
        previous = records.get(key, {}).get('status')
        if key in records:
            records[key]['last_attempt'] = attempt
            store.save(state)
        try:
            process(store, state, key, original_key, envelope, mail, triage, effects, verify, now)
        except Exception:
            failed = True
            if key not in records:
                records[key] = {'stage': 'classify', 'at': now().isoformat(), 'status': 'failed',
                                'summary': 'Local triage or message retrieval needs retry.'}
            else:
                records[key]['status'] = 'failed'
            records[key]['last_attempt'] = attempt
            if previous != 'failed':
                records[key]['updated'] = attempt
            stage = records[key]['stage']
            if stage in ('classify', 'capture', 'archiving', 'log', 'flag'):
                print(f'Inbox work pending at stage: {stage}', file=sys.stderr)
            store.save(state)
    if failed:
        raise RuntimeError('one or more messages remain retryable')


def process(store, state, key, original_key, envelope, mail, triage, effects, verify, now):
    records = state['records']
    record = records.get(key, {})
    stage = record.get('stage')
    capture = None
    if stage in (None, 'classify', 'capture'):
        if envelope is None:
            raise RuntimeError('source message is not in Inbox')
        raw = envelope['_raw'] if '_raw' in envelope else mail.read_raw(envelope['id'])
        message = triage.parse(raw)
        if stage == 'capture':
            capture = message
        else:
            sender = message['sender'].lower()
            listed = sender in SENDERS
            trusted = listed and verify(message, envelope)
            decision = triage.classify(message, trusted)
            outcome = decision['outcome']
            route = 'log'
            detail = 'Logged for the nightly digest.'
            if listed and not trusted:
                route, detail = 'review', 'Sender identity could not be verified; no request executed.'
            elif trusted and (outcome == 'capture' or (outcome == 'action'
                                                      and decision['action'] == 'capture')):
                route, detail = 'capture', 'Saved the message and eligible attachments.'
                capture = message
            elif trusted:
                route, detail = 'review', 'Request requires review; no action taken.'
            elif outcome == 'spam' and envelope.get('message-id'):
                route, detail = 'spam', 'Archived as clear spam.'
            elif outcome != 'log':
                route, detail = 'review', 'Classification requires review; no action taken.'
            record = records[key] = {
                'key': key, 'at': record.get('at', now().isoformat()), 'sender': clip(sender, 254),
                'subject': clip(message['subject'], 200), 'summary': clip(decision['summary'], 700),
                'stage': 'capture' if route == 'capture' else ('archiving' if route == 'spam' else 'log'),
                'route': route, 'status': 'pending', 'detail': detail,
                'source_id': envelope['id'], 'message_id': envelope.get('message-id'),
                'last_attempt': now().isoformat(),
            }
            store.save(state)
    if record['stage'] == 'archiving':
        record['archive_id'] = effects.archive(record['source_id'], record['message_id'])
        record['stage'] = 'log'
        record['updated'] = now().isoformat()
        record['archived_at'] = record['updated']
        store.save(state)
    if record['stage'] in ('log', 'capture'):
        pending = record['route'] == 'review' or (capture is not None and not capture['capture_complete'])
        record['status'] = 'pending' if pending else 'completed'
        if pending and capture is not None:
            record['detail'] = 'Capture incomplete; some material needs manual handling.'
        record['link'] = effects.log(record, capture=capture)
        record['stage'] = 'pending' if pending else 'flag'
        record['updated'] = now().isoformat()
        store.save(state)
    if record['stage'] == 'flag':
        if record['route'] == 'spam':
            effects.mark_seen('archive', record['archive_id'],
                              expected_identity='mid:' + record['message_id'].strip())
        else:
            if envelope is None:
                raise RuntimeError('cannot verify Seen; message left Inbox')
            effects.mark_seen('inbox', envelope['id'], expected_identity=original_key)
        record['status'] = 'completed'
        record['stage'] = 'done'
        record['updated'] = now().isoformat()
        store.save(state)


def digest(store, effects, now):
    state = store.load()
    if state is None:
        return
    local = now.astimezone(ZONE)
    day = local.date() if local.hour >= 21 else local.date() - timedelta(days=1)
    cutoff = datetime(day.year, day.month, day.day, 21, tzinfo=ZONE)
    day_id = day.isoformat()
    subject = f'Inigo inbox digest — {day_id}'
    digests = state['digests']
    if digests.get(day_id) == 'done':
        return
    if effects.sent_digest(subject):
        digests[day_id] = 'done'
        store.save(state)
        return
    if digests.get(day_id) == 'sending':
        raise RuntimeError('digest delivery uncertain; manual reconciliation required')
    if digests.get(day_id) == 'accepted':
        return
    previous = [datetime.fromisoformat(k).replace(hour=21, tzinfo=ZONE)
                for k, value in digests.items() if value in ('done', 'accepted') and k < day_id]
    start = max(previous) if previous else None
    records = []
    for record in state['records'].values():
        timestamp = record.get('updated', record.get('at'))
        if timestamp:
            changed = datetime.fromisoformat(timestamp)
            if (start is None or changed >= start) and changed < cutoff:
                records.append(record)
    archived = 0
    for record in state['records'].values():
        if record.get('archive_id') is not None:
            timestamp = record.get('archived_at') or record.get('updated') or record['at']
            moved = datetime.fromisoformat(timestamp)
            archived += (start is None or moved >= start) and moved < cutoff
    lines = [f'Clearly spam moved to Archive: {archived}', '']
    entries = ''
    omitted = 0
    # Prepend so a suspicious trailing label cannot displace an already
    # accepted entry. The credential check can match across line boundaries.
    for record in reversed(records):
        if record.get('route') == 'spam' and record['status'] == 'completed':
            continue
        entry = [f"- [{record['status']}] {record.get('sender', 'Unclassified')} — "
                 f"{record.get('subject', 'Message awaiting retry')}"]
        for field in ('summary', 'detail', 'link'):
            if record.get(field):
                entry.append(f'  {record[field]}')
        candidate = '\n'.join(entry) + '\n' + entries
        try:
            if len(candidate.encode()) > 120 * 1024:
                omitted += 1
                continue
            effects.validate_digest(subject, candidate)
        except (RuntimeError, UnicodeError):
            omitted += 1
            continue
        entries = candidate
    if omitted:
        noun = 'entry' if omitted == 1 else 'entries'
        lines.append(f'{omitted} {noun} omitted for privacy or size; check the inbox or SilverBullet.')
    if not records:
        lines.append('No new messages to report.')
    body = '\n'.join(lines) + '\n' + entries
    effects.validate_digest(subject, body)
    digests[day_id] = 'sending'
    store.save(state)
    effects.send_digest(subject, body)
    digests[day_id] = 'accepted'
    store.save(state)
    try:
        if effects.sent_digest(subject):
            digests[day_id] = 'done'
            store.save(state)
    except RuntimeError:
        print('Digest accepted by SMTP; Sent verification unavailable.', file=sys.stderr)


def old_mail_module():
    loader = SourceFileLoader('inbox_mail', str(Path(__file__).with_name('email-watch.py')))
    spec = spec_from_loader(loader.name, loader)
    if spec is None:
        raise RuntimeError('mail scanner module not available')
    module = module_from_spec(spec)
    loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('poll', 'digest', 'baseline'))
    args = parser.parse_args()
    root = Path(os.environ.get('STATE_DIRECTORY', '/var/lib/inigo-inbox'))
    os.umask(0o077)
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (root / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        store = State(root / 'state.json')
        if args.operation == 'baseline':
            if store.load() is None:
                keys = old_mail_module().envelopes()
                store.save({'version': 1, 'records': {identity(k): {'stage': 'baseline'} for k in keys},
                            'digests': {}})
            return
        import effects
        if args.operation == 'digest':
            digest(store, effects, now_eastern())
        else:
            import triage
            poll(store, old_mail_module(), triage, effects)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        print('Inbox automation failed; review retryable state and service configuration.', file=sys.stderr)
        sys.exit(1)
