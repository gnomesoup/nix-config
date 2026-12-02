#!/usr/bin/env python3
"""Deterministic Inbox gate; the reader is never imported by this process."""
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
import fcntl
import hashlib
import json
import sys
import os
from pathlib import Path
import subprocess
import tempfile
import time

COMMAND_TIMEOUT = 15
READER_TIMEOUT = 110
RUN_BUDGET = 165
MAX_PAGES = 20
BATCH_SIZE = 5
BODY_LIMIT = 12000
_deadline = None


def run_command(command, timeout, **kwargs):
    if _deadline is not None:
        timeout = min(timeout, _deadline - time.monotonic())
    if timeout <= 0:
        raise subprocess.TimeoutExpired(command, timeout)
    return subprocess.run(command, timeout=timeout, capture_output=True, check=True,
                          **kwargs)


class HTMLText(HTMLParser):
    """Render text only: never load URLs or execute active content."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = []
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'head', 'template'):
            self.hidden.append(tag)
        if not self.hidden and tag in ('p', 'br', 'div', 'li', 'tr'):
            self.text.append('\n')

    def handle_endtag(self, tag):
        if self.hidden and tag == self.hidden[-1]:
            self.hidden.pop()
        elif not self.hidden and tag in ('p', 'div', 'li', 'tr'):
            self.text.append('\n')

    def handle_data(self, data):
        if not self.hidden:
            self.text.append(data)


def body_text(mail):
    # get_body skips attachment subtrees and prefers plain alternatives.
    part = mail.get_body(preferencelist=('plain', 'html'))
    if part is None or part.get_filename():
        return ''
    text = part.get_content()
    if part.get_content_subtype() == 'html':
        parser = HTMLText()
        parser.feed(text)
        return ''.join(parser.text)
    return text


def read_raw(ident):
    return run_command(
        ['himalaya', '--account', 'proton', 'message', 'read', '--raw', str(ident)],
        timeout=COMMAND_TIMEOUT).stdout


def envelopes():
    found = {}
    for page in range(1, MAX_PAGES + 1):
        result = run_command(
            ['himalaya', '--account', 'proton', '--json', 'envelope', 'list',
             '--page-size', '100', '--page', str(page)],
            text=True, timeout=COMMAND_TIMEOUT)
        data = json.loads(result.stdout)
        if (not isinstance(data, dict) or data.get('queued') != 0
                or not isinstance(data.get('envelopes'), list)):
            raise ValueError('Incomplete mailbox response')
        if not data['envelopes']:
            return found
        for item in data['envelopes']:
            if (not isinstance(item, dict) or not isinstance(item.get('id'), str)
                    or not item['id'].isascii() or not item['id'].isalnum()):
                raise ValueError('Invalid envelope identifier')
            mid = item.get('message-id')
            if mid is not None and not isinstance(mid, str):
                raise ValueError('Invalid message identity')
            if isinstance(mid, str) and mid.strip():
                key = 'mid:' + mid.strip()
            else:
                # Hash the full raw message, not mutable flags, local IDs or subject.
                # Cache it for a new-message batch so it is not fetched twice.
                item['_raw'] = read_raw(item['id'])
                key = 'raw:' + hashlib.sha256(item['_raw']).hexdigest()
            found.setdefault(key, item)
    raise ValueError('Mailbox pagination limit')


def save_state(path, processed):
    fd, temporary = tempfile.mkstemp(prefix='.state-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as output:
            json.dump({'version': 1, 'processed': sorted(processed)}, output)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main():
    global _deadline
    _deadline = time.monotonic() + RUN_BUDGET
    root = Path(os.environ.get('HERMES_HOME', str(Path.home() / '.hermes'))) / 'email-watch'
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    root.chmod(0o700)
    fd = os.open(root / 'lock', os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, 'a') as lock:
        os.fchmod(lock.fileno(), 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        poll(root / 'state.json')


def poll(path):
    current = envelopes()
    if not path.exists():
        save_state(path, set(current))
        return
    state = json.loads(path.read_text())
    if (not isinstance(state, dict) or state.get('version') != 1
            or not isinstance(state.get('processed'), list)
            or not all(isinstance(key, str) and key.startswith(('mid:', 'raw:'))
                       for key in state['processed'])):
        raise ValueError('Invalid state; refusing to reset baseline')
    path.chmod(0o600)
    processed = set(state['processed'])
    if not set(current) - processed:
        return
    selected = [key for key in current if key not in processed][:BATCH_SIZE]
    messages = []
    for key in selected:
        item = current[key]
        raw = item['_raw'] if '_raw' in item else read_raw(item['id'])
        mail = BytesParser(policy=policy.default).parsebytes(raw)
        body = body_text(mail)
        messages.append({'id': str(item['id']), 'message_id': item.get('message-id', ''),
                         'subject': item.get('subject', ''), 'from': item.get('from', ''),
                         'date': item.get('date', ''), 'body': body[:BODY_LIMIT],
                         'truncated': len(body) > BODY_LIMIT,
                         'attachments_skipped': sum(
                             1 for part in mail.walk()
                             if part.get_content_disposition() == 'attachment'
                             or part.get_filename())})
    result = run_command(
        [sys.executable, str(Path(__file__).with_name('email_reader.py'))],
        input=json.dumps(messages), text=True, timeout=READER_TIMEOUT)
    summary = result.stdout.strip()
    if not summary:
        raise ValueError('Reader returned no summary')
    save_state(path, processed | set(selected))
    print(summary)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        # Neither subprocess stderr nor mailbox content belongs in cron logs.
        print('Email watch failed; check mailbox/reader availability.',
              file=sys.stderr)
        sys.exit(1)
