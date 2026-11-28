#!/usr/bin/env python3
"""Watch Carved's newest iPhone 18 Pro slices; email only newly seen IDs."""
import argparse
import fcntl
import html
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.request import Request, urlopen

HOME = Path(os.environ.get('HERMES_HOME', Path.home() / '.hermes'))
STATE = HOME / 'price-watches' / 'carved-iphone-18-pro.json'
COLLECTIONS = {
    'iphone-18-pro-solid-wood-phone-cases': 'Solid wood',
    'iphone-18-pro-live-edge-phone-cases': 'Live Edge',
}


class Cards(HTMLParser):
    def __init__(self):
        super().__init__()
        self.cards = []
        self.card = None
        self.text = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'a' and 'product-item-link' in attrs.get('class', '').split():
            self.card = {'url': 'https://www.carved.com' + attrs['href']}
            self.text = []
        if self.card is not None and tag == 'img':
            self.card['name'] = attrs.get('alt', '')
            self.card['image'] = attrs.get('src', '').replace('width=100&', 'width=600&')

    def handle_data(self, data):
        if self.card is not None:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag == 'a' and self.card is not None:
            match = re.search(r'-(\d+)$', self.card['url'])
            prices = re.findall(r'\$[\d,]+\.\d{2}', ' '.join(self.text))
            if match and self.card.get('name') and prices:
                self.card.update(id=int(match[1]), price=prices[0])
                self.cards.append(self.card)
            self.card = None


def fetch(slug):
    url = f'https://www.carved.com/collections/{slug}?sort=newest'
    req = Request(url, headers={'User-Agent': 'Inigo personal availability watch'})
    with urlopen(req, timeout=35) as response:
        document = response.read().decode('utf-8')
    if f'<h1' not in document or 'iPhone 18 Pro' not in document:
        raise RuntimeError(f'Unexpected collection page: {slug}')
    parser = Cards()
    parser.feed(document)
    cards = list({p['id']: p for p in parser.cards}.values())
    if not cards:
        raise RuntimeError(f'No parseable product cards: {slug}; preserving baseline')
    if any('/iphone-18-pro-' not in p['url'] for p in cards):
        raise RuntimeError('Wrong device in parsed products')
    return cards


def candidates(cards, previous):
    # Newly published cards lead the newest-first listing even when their slice
    # numbers are older. Unseen cards after known stock may just be backfill.
    found_known = False
    result = []
    for product in cards:
        if str(product['id']) in previous['seen']:
            found_known = True
        elif not found_known or product['id'] > previous['high_water_id']:
            result.append(product)
    return result


def save(state):
    temporary = STATE.with_suffix('.tmp')
    temporary.write_text(json.dumps(state, indent=2) + '\n')
    temporary.replace(STATE)


def run(baseline=False):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    with STATE.with_suffix('.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(STATE.read_text()) if STATE.exists() else None
        if not state and not baseline:
            raise RuntimeError('Missing baseline; refusing to alert on existing stock')
        current = {slug: fetch(slug) for slug in COLLECTIONS}
        now = datetime.now(timezone.utc).isoformat()
        if baseline:
            if state:
                raise RuntimeError('Baseline already exists; refusing to reset')
            state = {'recipient': 'michael@mmjo.com', 'baseline_at': now,
                     'collections': {}, 'last_checked_at': now}
        alerts = []
        for slug, cards in current.items():
            previous = state['collections'].get(slug)
            if previous:
                alerts.extend((COLLECTIONS[slug], p) for p in candidates(cards, previous))
            else:
                previous = {'high_water_id': 0, 'seen': {}}
            previous['high_water_id'] = max(previous['high_water_id'],
                                            max(p['id'] for p in cards))
            previous['seen'].update({str(p['id']): p for p in cards})
            state['collections'][slug] = previous
        if alerts:
            body = ['New Carved iPhone 18 Pro slices', '', f'Checked: {now}', '']
            for label, product in alerts:
                body += [f'{label}: {product["name"]}',
                         f'Listed price: {product["price"]} USD (before shipping/tax)',
                         product['url'], f'Photo: {product["image"]}', '']
            body += ['Availability can change; no inventory is reserved.']
            subject = f'Carved: {len(alerts)} new iPhone 18 Pro slices'
            subprocess.run(['himalaya', '--account', 'proton', 'message', 'compose',
                            '--from', 'inigo@mmjo.com', '--to', state['recipient'],
                            '--subject', subject, '--no-save', '--send'],
                           input='\n'.join(body), text=True, capture_output=True,
                           check=True, timeout=45)
            # Commit SMTP acceptance before any fallible IMAP verification.
            state['last_alert_at'] = now
            state['last_checked_at'] = now
            save(state)
            try:
                sent = subprocess.run(['himalaya', '--account', 'proton', '--json',
                                       'envelope', 'list', '--mailbox', 'Sent',
                                       '--page-size', '20'], capture_output=True,
                                      text=True, check=True, timeout=35)
                envelopes = json.loads(sent.stdout)['envelopes']
                verified = any(e.get('subject') == subject and
                               any(a.get('email') == state['recipient']
                                   for a in e.get('to', [])) for e in envelopes)
            except (OSError, subprocess.SubprocessError, ValueError,
                    KeyError, TypeError, AttributeError):
                verified = False
            if not verified:
                state['verification_warning'] = 'SMTP accepted; Sent not yet visible'
                print('WARNING: SMTP accepted alert but Sent readback not yet visible',
                      file=sys.stderr)
        state['last_checked_at'] = now
        save(state)
        if baseline:
            print(json.dumps({'baseline_at': now, 'observed': {
                slug: len(cards) for slug, cards in current.items()}}))
        elif alerts:
            print(f'Email accepted: {len(alerts)} new slices')


if __name__ == '__main__':
    args = argparse.ArgumentParser()
    args.add_argument('--baseline', action='store_true')
    options = args.parse_args()
    run(options.baseline)
