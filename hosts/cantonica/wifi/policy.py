"""Pure recovery policy. Time is injected and measured monotonically."""


from dataclasses import dataclass


def classify(privacy, rsn, wpa):
    """Support only open and RSN personal; never guess at enterprise/OWE/WEP."""
    if (rsn | wpa) - {'psk', 'sae'}:
        return 'unsupported'
    if 'sae' in rsn:
        return 'wpa3'
    if 'psk' in rsn:
        return 'wpa2'
    if not privacy and not rsn and not wpa:
        return 'open'
    return 'unsupported'


@dataclass(frozen=True)
class Network:
    ssid: bytes
    security: str
    signature: tuple
    strength: int
    path: str

    @property
    def key(self):
        return self.ssid, self.signature

    @property
    def label(self):
        # Do not let SSID control characters affect UI layout.
        return ''.join(c if c.isprintable() else '�' for c in self.ssid.decode('utf-8', 'replace'))


def dedupe(networks):
    chosen = {}
    for network in networks:
        if network.ssid and (network.key not in chosen or
                             network.strength > chosen[network.key].strength):
            chosen[network.key] = network
    return sorted(chosen.values(), key=lambda n: (-n.strength, n.ssid, n.signature))


class Recovery:
    def __init__(self):
        self.since = None
        self.suppressed = False

    def dismiss(self):
        self.suppressed = True

    def manual(self):
        self.suppressed = True
        return True

    def tick(self, now, associated):
        if associated:
            self.since = None
            self.suppressed = False
            return False
        if self.since is None:
            self.since = now
        if not self.suppressed and now - self.since >= 45:
            self.suppressed = True
            return True
        return False
