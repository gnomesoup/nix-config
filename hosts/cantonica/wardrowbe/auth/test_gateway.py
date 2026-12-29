"""Real gateway regression, NOT full Wardrowbe/NextAuth acceptance.

WARDROWBE_GATEWAY_FIXTURE names JSON with nginxConfig and autheliaSettings
from check.nix. Requires nginx, authelia, argon2-cffi and cryptography. Only
ports, runtime paths, TLS/header credentials and Kamino's test surrogate are
adapted; application backends are recording HTTP stubs. No production access.
"""

import base64
import copy
import datetime
from email.utils import parsedate_to_datetime
import http.client
import http.cookies
import http.server
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from urllib.parse import parse_qs, urlsplit


HOSTS = ("cantonica.tailbb897.ts.net", "wardrobe.mmjo.com")


class Recorder(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.records.append((self.path, dict(self.headers.items())))
        body = self.server.label.encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class GatewayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = os.environ.get("WARDROWBE_GATEWAY_FIXTURE")
        if not fixture:
            raise unittest.SkipTest("WARDROWBE_GATEWAY_FIXTURE not supplied")
        cls.nginx = shutil.which("nginx")
        cls.authelia = shutil.which("authelia")
        redis = shutil.which("redis-server")
        if not cls.nginx or not cls.authelia or not redis:
            raise RuntimeError("fixture supplied but nginx, authelia, or redis unavailable")
        from argon2 import PasswordHasher
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID

        cls.temp = tempfile.TemporaryDirectory(prefix="wardrowbe-gateway-", dir=os.environ.get("TMPDIR"))
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.root.chmod(0o700)
        cls.processes = []
        cls.addClassCleanup(cls.stop_processes)
        cls.servers = {}
        for port, label in ((18080, "private"), (18082, "public"), (18081, "api")):
            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Recorder)
            server.daemon_threads = True
            server.records = []
            server.label = label
            cls.servers[port] = server
            cls.addClassCleanup(server.server_close)
            cls.addClassCleanup(server.shutdown)
            threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.gateway_port = cls.free_port()
        cls.auth_port = cls.free_port()
        cls.password = secrets.token_urlsafe(32)
        cls.header_secret = secrets.token_hex(32)
        cls.bearer = "Bearer " + secrets.token_urlsafe(24)
        (cls.root / "header.conf").write_text(
            f'proxy_set_header X-Forward-Auth-Secret "{cls.header_secret}";\n'
        )
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, HOSTS[0])])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(minutes=1))
                .not_valid_after(now + datetime.timedelta(days=1))
                .add_extension(x509.SubjectAlternativeName([x509.DNSName(HOSTS[0])]), False)
                .sign(key, hashes.SHA256()))
        (cls.root / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        (cls.root / "key.pem").write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        cls.tls = ssl.create_default_context(cafile=str(cls.root / "cert.pem"))
        data = json.loads(Path(fixture).read_text())
        settings = copy.deepcopy(data["autheliaSettings"])
        settings["server"]["address"] = f"tcp://127.0.0.1:{cls.auth_port}/authelia"
        settings["authentication_backend"]["file"]["path"] = str(cls.root / "users.yml")
        settings["storage"]["local"]["path"] = str(cls.root / "db.sqlite3")
        settings["storage"]["encryption_key"] = secrets.token_hex(32)
        settings["session"]["secret"] = secrets.token_hex(32)
        cls.redis_socket = cls.root / "redis.sock"
        settings["session"]["redis"]["host"] = str(cls.redis_socket)
        cls.redis_args = [redis, "--port", "0", "--unixsocket", str(cls.redis_socket),
                          "--unixsocketperm", "660", "--dir", str(cls.root),
                          "--appendonly", "yes", "--appendfsync", "everysec"]
        oidc = settings["identity_providers"]["oidc"]
        oidc["hmac_secret"] = secrets.token_hex(32)
        oidc["jwks"] = [{"key": key.private_bytes(serialization.Encoding.PEM,
                       serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()}]
        settings["identity_validation"] = {"reset_password": {"jwt_secret": secrets.token_hex(32)}}
        settings["notifier"]["filesystem"]["filename"] = str(cls.root / "notifications.txt")
        (cls.root / "users.yml").write_text(json.dumps({"users": {"gateway-user": {
            "displayname": "Gateway User", "email": "gateway@example.invalid",
            "password": PasswordHasher().hash(cls.password), "groups": ["wardrowbe"]}}}))
        (cls.root / "authelia.yml").write_text(json.dumps(settings))
        config = Path(data["nginxConfig"]).read_text()
        config = config.replace("/run/nginx/nginx.pid", str(cls.root / "nginx.pid"))
        config = config.replace("worker_processes auto;", "worker_processes 1;")
        config = config.replace("listen 0.0.0.0:443 ssl;", f"listen 127.0.0.1:{cls.gateway_port} ssl;")
        config = config.replace("listen [::]:443 ssl;", "")
        config = config.replace("/run/wardrowbe-tls/", str(cls.root) + "/")
        config = config.replace("/run/credentials/nginx.service/wardrowbe-header.conf", str(cls.root / "header.conf"))
        # Only this exact Kamino IPv4 address becomes a loopback surrogate.
        # 127.0.0.1 remains UNtrusted; no blanket loopback/CIDR trust is added.
        config = config.replace("set_real_ip_from 100.78.62.127;", "set_real_ip_from 127.0.0.2;")
        for old, server in cls.servers.items():
            config = config.replace(f"127.0.0.1:{old}", f"127.0.0.1:{server.server_port}")
        config = config.replace("127.0.0.1:9091", f"127.0.0.1:{cls.auth_port}")
        # Override compiled-in NixOS log/cache defaults with isolated paths.
        runtime = "access_log off;\n" + "\n".join(
            f"{kind}_temp_path {cls.root / (kind + '-temp')};"
            for kind in ("client_body", "proxy", "fastcgi", "uwsgi", "scgi")
        )
        config = config.replace("http {", "http {\n" + runtime, 1)
        (cls.root / "logs").mkdir()
        (cls.root / "nginx.conf").write_text(config)
        cls.authelia_args = [cls.authelia, "--config", str(cls.root / "authelia.yml")]
        cls.start_redis()
        cls.start(cls.authelia_args, "authelia")
        cls.wait_port(cls.auth_port)
        cls.start([cls.nginx, "-e", str(cls.root / "nginx-error.log"), "-p", str(cls.root) + "/", "-c", str(cls.root / "nginx.conf")], "nginx")
        cls.wait_port(cls.gateway_port)

    @classmethod
    def free_port(cls):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]

    @classmethod
    def start_redis(cls):
        cls.start(cls.redis_args, "redis")
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if cls.processes[-1].poll() is not None:
                break
            with socket.socket(socket.AF_UNIX) as sock:
                try:
                    sock.connect(str(cls.redis_socket))
                    return
                except OSError:
                    time.sleep(0.05)
        raise RuntimeError("session Redis failed to start")

    @classmethod
    def start(cls, args, name):
        log = (cls.root / (name + ".log")).open("wb")
        cls.addClassCleanup(log.close)
        cls.processes.append(subprocess.Popen(args, cwd=cls.root, stdout=log, stderr=log))

    @classmethod
    def stop_processes(cls):
        for process in reversed(cls.processes):
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)

    @classmethod
    def wait_port(cls, port):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if any(p.poll() is not None for p in cls.processes):
                raise RuntimeError("gateway subprocess exited; logs withheld to avoid credential disclosure")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("gateway subprocess readiness timeout")

    def request(self, host, path="/", *, method="GET", payload=None, cookie=None, headers=None, source="127.0.0.1"):
        # Traefik validates the Tailnet TLS name while preserving HTTP Host.
        conn = http.client.HTTPSConnection(host, timeout=30, context=self.tls)
        raw = socket.create_connection(("127.0.0.1", self.gateway_port), timeout=30, source_address=(source, 0))
        conn.sock = self.tls.wrap_socket(raw, server_hostname=HOSTS[0])
        sent = {"Host": host, "Origin": f"https://{host}", "Referer": f"https://{host}/authelia/"}
        if cookie:
            sent["Cookie"] = cookie
        if headers:
            sent.update(headers)
        body = None
        if payload is not None:
            body = json.dumps(payload)
            sent["Content-Type"] = "application/json"
        try:
            conn.request(method, path, body=body, headers=sent)
            response = conn.getresponse()
            return response.status, response.getheaders(), response.read()
        finally:
            conn.close()

    def redirected(self, response, host):
        status, headers, _ = response
        self.assertTrue(status == 302, "unauthenticated request must redirect")
        target = urlsplit(dict(headers).get("Location", ""))
        self.assertTrue(target.scheme == "https" and target.netloc == host, "redirect must retain origin")
        self.assertTrue(target.path == "/authelia/", "redirect must target auth portal")
        rd = parse_qs(target.query).get("rd", [""])[0]
        self.assertTrue(rd.startswith(f"https://{host}/"), "return URL must retain origin")

    def login(self, host, remember=False):
        status, headers, _ = self.request(host, "/authelia/api/firstfactor", method="POST", payload={
            "username": "gateway-user", "password": self.password,
            "keepMeLoggedIn": remember, "targetURL": f"https://{host}/"})
        self.assertTrue(status == 200, "synthetic password login must succeed")
        jar = http.cookies.SimpleCookie()
        for name, value in headers:
            if name.lower() == "set-cookie":
                jar.load(value)
        self.assertTrue("wardrowbe_auth" in jar, "login must issue session cookie")
        morsel = jar["wardrowbe_auth"]
        self.assertTrue(morsel["domain"].lstrip(".") == host, "cookie must match origin")
        self.assertTrue(bool(morsel["secure"]) and bool(morsel["httponly"]), "cookie must be secure and HttpOnly")
        if remember:
            expiry = parsedate_to_datetime(morsel["expires"])
            remaining = expiry - datetime.datetime.now(datetime.timezone.utc)
            self.assertLess(abs(remaining - datetime.timedelta(days=185)), datetime.timedelta(seconds=30))
        else:
            if morsel["expires"]:
                remaining = parsedate_to_datetime(morsel["expires"]) - datetime.datetime.now(datetime.timezone.utc)
                self.assertLessEqual(remaining, datetime.timedelta(hours=1, seconds=30))
            self.assertLessEqual(int(morsel["max-age"] or 0), 3600)
        return "wardrowbe_auth=" + morsel.value

    def forged(self):
        return {"Remote-User": "attacker", "Remote-Email": "attacker@example.invalid",
                "Remote-Name": "Attacker", "Remote-Groups": "admins",
                "X-Forward-Auth-Secret": "forged", "Authorization": self.bearer,
                "X-Forwarded-Host": "attacker.invalid", "X-Forwarded-Proto": "http",
                "X-Forwarded-For": "198.51.100.17, 203.0.113.29", "X-Real-IP": "198.51.100.17"}

    def test_unauthenticated_origins_and_forged_identity(self):
        for host in HOSTS:
            with self.subTest(origin=host):
                before = sum(len(s.records) for s in self.servers.values())
                for path in ("/", "/api/v1/wardrobe"):
                    self.redirected(self.request(host, path), host)
                    self.redirected(self.request(host, path, headers=self.forged()), host)
                    basic = base64.b64encode(("gateway-user:" + self.password).encode()).decode()
                    self.redirected(self.request(host, path, headers={"Authorization": "Basic " + basic}), host)
                self.assertTrue(before == sum(len(s.records) for s in self.servers.values()), "unauthenticated traffic reached backend")
                status, _, _ = self.request(host, "/internal/authelia/authz")
                self.assertTrue(status == 404, "internal authz endpoint must not be externally accessible")

    def test_public_http_host_requires_only_tailnet_upstream_certificate(self):
        self.redirected(self.request(HOSTS[1]), HOSTS[1])
        # The real upstream certificate covers the Tailnet name, NOT the public
        # domain. Public TLS terminates at Kamino; it uses Tailnet SNI upstream.
        with socket.create_connection(("127.0.0.1", self.gateway_port), timeout=10) as raw:
            with self.assertRaises(ssl.SSLCertVerificationError):
                with self.tls.wrap_socket(raw, server_hostname=HOSTS[1]):
                    pass

    def test_mobile_route_only_proxies_api_and_preserves_bearer_without_proxy_identity(self):
        host = "wardrobe-api.mmjo.com"
        server = self.servers[18081]
        for path in ("/", "/api/auth/session", "/authelia/"):
            self.assertEqual(self.request(host, path)[0], 404)
        before = len(server.records)
        status, _, body = self.request(host, "/api/v1/auth/config", headers=self.forged())
        self.assertEqual((status, body), (200, b"api"))
        self.assertEqual(len(server.records), before + 1)
        path, headers = server.records[-1]
        self.assertEqual(path, "/api/v1/auth/config")
        upstream = {k.lower(): v for k, v in headers.items()}
        self.assertTrue(upstream.get("authorization") == self.bearer)
        self.assertEqual(upstream.get("host"), host)
        self.assertNotIn("x-forward-auth-secret", upstream)
        self.assertFalse(any(k.startswith("remote-") for k in upstream))

    def test_mobile_issuer_discovery(self):
        host = HOSTS[1]
        issuer = f"https://{host}/authelia"
        status, _, body = self.request(host, "/authelia/.well-known/openid-configuration")
        self.assertEqual(status, 200)
        discovery = json.loads(body)
        self.assertEqual(discovery["issuer"], issuer)
        self.assertIn("S256", discovery["code_challenge_methods_supported"])
        for endpoint in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
            self.assertTrue(discovery[endpoint].startswith(issuer + "/"))
        status, _, body = self.request(host, urlsplit(discovery["jwks_uri"]).path)
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["keys"])

    def test_password_session_routing_headers_and_client_ip(self):
        for host in HOSTS:
            with self.subTest(origin=host):
                cookie = self.login(host)
                frontend = 18082 if host == HOSTS[1] else 18080
                for port, path in ((frontend, "/gateway-probe"), (18081, "/api/v1/gateway-probe")):
                    for source, expected_ip in (("127.0.0.1", "127.0.0.1"), ("127.0.0.2", "203.0.113.29")):
                        server = self.servers[port]
                        before = len(server.records)
                        status, _, body = self.request(host, path, cookie=cookie, headers=self.forged(), source=source)
                        self.assertTrue(status == 200 and body == server.label.encode(), "authenticated routing failed")
                        self.assertTrue(len(server.records) == before + 1, "wrong recording backend")
                        recorded_path, recorded = server.records[-1]
                        h = {k.lower(): v for k, v in recorded.items()}
                        self.assertTrue(recorded_path == path, "proxy must preserve path")
                        for key, expected in (("remote-user", "gateway-user"), ("remote-email", "gateway@example.invalid"),
                                              ("remote-name", "Gateway User"), ("remote-groups", None),
                                              ("x-forward-auth-secret", self.header_secret), ("authorization", self.bearer),
                                              ("host", host), ("x-forwarded-host", host), ("x-forwarded-proto", "https"),
                                              ("x-forwarded-for", expected_ip), ("x-real-ip", expected_ip)):
                            self.assertTrue(h.get(key) == expected, "gateway header replacement failed: " + key)

    def test_remember_me_survives_service_restart(self):
        host = HOSTS[0]
        cookie = self.login(host, remember=True)
        self.assertEqual(self.request(host, cookie=cookie)[0], 200)
        cls = type(self)
        # Leave Nginx running. Restart the identity provider and Redis from disk.
        redis, authelia = cls.processes[-3:-1]
        for process in (authelia, redis):
            process.terminate()
            self.assertEqual(process.wait(timeout=10), 0)
            cls.processes.remove(process)
        cls.start_redis()
        cls.start(cls.authelia_args, "authelia")
        cls.wait_port(cls.auth_port)
        self.assertEqual(self.request(host, cookie=cookie)[0], 200)

    def test_logout_invalidates_only_host_session(self):
        sessions = {host: self.login(host) for host in HOSTS}
        for index, host in enumerate(HOSTS):
            status, headers, _ = self.request(host, "/authelia/api/logout", method="POST", payload={}, cookie=sessions[host])
            self.assertTrue(status == 200, "logout API must succeed")
            cleared = http.cookies.SimpleCookie()
            for name, value in headers:
                if name.lower() == "set-cookie":
                    cleared.load(value)
            self.assertTrue("wardrowbe_auth" in cleared, "logout must invalidate cookie")
            morsel = cleared["wardrowbe_auth"]
            # Authelia 4.39 emits a host-only expiry cookie (no Domain).
            # Backend session revocation is verified by replaying the old value.
            self.assertTrue(morsel["domain"].lstrip(".") in ("", host), "logout cookie must not target another host")
            self.assertTrue(not morsel.value or morsel["max-age"] in ("0", "-1"), "logout must clear cookie")
            self.redirected(self.request(host, cookie=sessions[host]), host)
            self.redirected(self.request(host, "/api/v1/gateway-probe", cookie=sessions[host]), host)
            if index == 0:
                self.assertTrue(self.request(HOSTS[1], cookie=sessions[HOSTS[1]])[0] == 200,
                                "logging out one origin must not destroy other origin session")


if __name__ == "__main__":
    unittest.main()
