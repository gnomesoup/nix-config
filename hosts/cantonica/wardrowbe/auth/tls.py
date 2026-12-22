"""Cache-first local TLS lifecycle. Never print command output or key material."""
import argparse
import datetime
import os
from pathlib import Path
import pwd
import subprocess
import sys
import tempfile
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from auth import directory, locked, read_private, write_private


def pair(path, hostname):
    dfd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        cert_text = read_private(dfd, 'cert.pem')
        key_text = read_private(dfd, 'key.pem')
    finally:
        os.close(dfd)
    cert = x509.load_pem_x509_certificate(cert_text.encode())
    key = serialization.load_pem_private_key(key_text.encode(), None)
    now = datetime.datetime.now(datetime.timezone.utc)
    if not cert.not_valid_before_utc <= now < cert.not_valid_after_utc:
        raise ValueError('certificate not currently valid')
    if hostname not in cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName):
        raise ValueError('certificate hostname mismatch')
    pub = lambda value: value.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    if pub(key.public_key()) != pub(cert.public_key()):
        raise ValueError('certificate key mismatch')
    return cert_text, key_text


def publish(runtime, cert, key, owner=None, group=None):
    dfd = directory(runtime)
    try:
        write_private(dfd, 'cert.pem', cert, owner)
        write_private(dfd, 'key.pem', key, owner)
        for name in ('cert.pem', 'key.pem'):
            os.chmod(name, 0o400, dir_fd=dfd, follow_symlinks=False)
        if group is not None:
            os.fchown(dfd, -1, group)
        os.fchmod(dfd, 0o750)
    finally:
        os.close(dfd)


def ensure(cache, runtime, hostname, fetch=None, renew=False, reload=None, owner=None, group=None):
    cache = Path(cache)
    with locked(cache) as dfd:
        try:
            current = pair(cache, hostname)
        except (OSError, ValueError, x509.ExtensionNotFound):
            current = None
        if current is not None and not renew:
            publish(runtime, *current, owner, group)
            return False
        try:
            with tempfile.TemporaryDirectory(prefix='.issue-', dir=cache) as staging:
                if fetch is None:
                    raise ValueError('certificate fetch not configured')
                fetch(Path(staging))
                fresh = pair(staging, hostname)
                # Validate both before replacing either cached file.
                write_private(dfd, 'key.pem', fresh[1])
                write_private(dfd, 'cert.pem', fresh[0])
            publish(runtime, *fresh, owner, group)
        except Exception:
            if current is not None:
                # A failed best-effort renewal must not destroy usable cached TLS.
                write_private(dfd, 'key.pem', current[1])
                write_private(dfd, 'cert.pem', current[0])
                publish(runtime, *current, owner, group)
                return False
            raise ValueError('no usable cached TLS certificate and issuance failed') from None
        if renew and reload is not None:
            reload()
        return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['bootstrap', 'renew'])
    parser.add_argument('--tailscale', required=True)
    parser.add_argument('--systemctl', required=True)
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise ValueError('root required')
    host = 'cantonica.tailbb897.ts.net'
    def fetch(path):
        subprocess.run([args.tailscale, 'cert', '--cert-file=' + str(path / 'cert.pem'), '--key-file=' + str(path / 'key.pem'), host],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90, check=True)
    def reload():
        active = subprocess.run([args.systemctl, 'is-active', '--quiet', 'nginx.service'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if active.returncode == 0:
            # Do not start nginx or wait on its dependency transaction.
            subprocess.run([args.systemctl, '--no-block', 'reload', 'nginx.service'], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    nginx = pwd.getpwnam('nginx')
    ensure('/var/lib/wardrowbe/tls', '/run/wardrowbe-tls', host, fetch=fetch, renew=args.mode == 'renew', reload=reload,
           owner=nginx.pw_uid, group=nginx.pw_gid)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        # Never include subprocess stderr, input PEM, or exception details.
        if 'renew' in sys.argv[1:2]:
            print('Wardrowbe TLS renewal unavailable; cached files retained.', file=sys.stderr)
        else:
            sys.exit('Wardrowbe TLS bootstrap failed; no usable certificate (no key material logged)')
