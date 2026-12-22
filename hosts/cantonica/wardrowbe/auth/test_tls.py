"""TLS lifecycle fixtures: no tailscaled, network or deployment key access."""
import datetime
import importlib.util
from pathlib import Path
import tempfile
import unittest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

HERE = Path(__file__).resolve().parent
HOST = 'cantonica.tailbb897.ts.net'


def fixture(path, days=30):
    path.mkdir(mode=0o700, exist_ok=True)
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, HOST)])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=days)).add_extension(x509.SubjectAlternativeName([x509.DNSName(HOST)]), False)
            .sign(key, hashes.SHA256()))
    (path / 'cert.pem').write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (path / 'key.pem').write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    for p in path.iterdir():
        p.chmod(0o600)


class TLSTests(unittest.TestCase):
    def load(self):
        self.assertTrue((HERE / 'tls.py').exists(), 'certificate lifecycle not implemented')
        spec = importlib.util.spec_from_file_location('wardrowbe_tls', HERE / 'tls.py')
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_cached_valid_certificate_boots_without_network_and_publishes_private_files(self):
        tls = self.load()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture(root / 'cache')
            before = (root / 'cache/key.pem').read_bytes()
            calls = []
            tls.ensure(root / 'cache', root / 'runtime', HOST, fetch=lambda _: calls.append('network'))
            self.assertEqual(calls, [])
            self.assertTrue(before == (root / 'cache/key.pem').read_bytes(), 'cached key changed unexpectedly')
            self.assertEqual(before, (root / 'runtime/key.pem').read_bytes())
            self.assertEqual((root / 'runtime/key.pem').stat().st_mode & 0o777, 0o400)
    def test_missing_certificate_fetches_and_renewal_failure_preserves_cache(self):
        tls = self.load()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            calls = []
            def fetch(path):
                calls.append('fetch')
                fixture(path)
            changed = tls.ensure(root / 'cache', root / 'runtime', HOST, fetch=fetch)
            self.assertTrue(changed)
            self.assertEqual(calls, ['fetch'])
            before = (root / 'cache/key.pem').read_bytes()
            def fail(_):
                raise OSError('fixture network unavailable')
            self.assertFalse(tls.ensure(root / 'cache', root / 'runtime', HOST, fetch=fail, renew=True))
            self.assertTrue(before == (root / 'cache/key.pem').read_bytes(), 'cached key changed unexpectedly')
            reloaded = []
            self.assertTrue(tls.ensure(root / 'cache', root / 'runtime', HOST, fetch=fetch, renew=True, reload=lambda: reloaded.append(True)))
            self.assertEqual(reloaded, [True])
            self.assertNotEqual(before, (root / 'cache/key.pem').read_bytes())

    def test_missing_invalid_and_mismatched_cert_fail_closed(self):
        tls = self.load()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def fail(_):
                raise OSError('fixture unavailable')
            with self.assertRaises(ValueError):
                tls.ensure(root / 'cache', root / 'runtime', HOST, fetch=fail)
            fixture(root / 'cache')
            fixture(root / 'other')
            (root / 'cache/key.pem').write_bytes((root / 'other/key.pem').read_bytes())
            with self.assertRaises(ValueError):
                tls.ensure(root / 'cache', root / 'runtime', HOST, fetch=fail)
            self.assertFalse((root / 'runtime/key.pem').exists())
    def test_failed_publish_does_not_replace_cached_pair(self):
        from unittest.mock import patch
        tls = self.load()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture(root / 'cache')
            before = (root / 'cache/key.pem').read_bytes()
            real_publish = tls.publish
            count = []
            def publish(*args, **kwargs):
                count.append(True)
                if len(count) == 1:
                    raise OSError('fixture failed runtime write')
                return real_publish(*args, **kwargs)
            with patch.object(tls, 'publish', publish):
                self.assertFalse(tls.ensure(root / 'cache', root / 'runtime', HOST, fetch=fixture, renew=True))
            self.assertTrue(before == (root / 'cache/key.pem').read_bytes(), 'cached key changed unexpectedly')


if __name__ == '__main__':
    unittest.main()
