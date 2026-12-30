"""Verify Nginx enforcing CSP headers and external blocking of internal service endpoints."""
import datetime
import http.client
import os
import pathlib
import ssl
import subprocess
import tempfile
import time
import unittest
from uuid import uuid4
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

HTTP_PORT = int(os.environ.get("EXAMGUARDIAN_TEST_HARDEN_HTTP_PORT", "55081"))
TLS_PORT = int(os.environ.get("EXAMGUARDIAN_TEST_HARDEN_TLS_PORT", "55444"))


def _docker_available() -> bool:
    if os.environ.get("CI", "").lower() == "true":
        return True
    try:
        res = subprocess.run(["docker", "info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        return res.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@unittest.skipUnless(_docker_available(), "Requires running Docker daemon")
class NginxHardeningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix="examguardian-nginx-harden-")
        root = pathlib.Path(cls.directory.name)
        cls.addClassCleanup(cls.directory.cleanup)
        cls.root = root
        cls.name = "examguardian-nginx-harden-" + uuid4().hex[:8]
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=1))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .sign(key, hashes.SHA256())
        )
        (root / "fullchain.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        (root / "privkey.pem").write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        config = pathlib.Path(__file__).resolve().parents[1] / "monitor/nginx.tls.conf"
        landing = pathlib.Path(__file__).resolve().parents[1] / "Landing"
        subprocess.run(
            [
                "docker", "run", "-d", "--name", cls.name,
                "-p", f"127.0.0.1:{TLS_PORT}:443",
                "-p", f"127.0.0.1:{HTTP_PORT}:80",
                "--add-host", "api:127.0.0.1",
                "--add-host", "ai_service:127.0.0.1",
                "--mount", f"type=bind,source={config},target=/etc/nginx/conf.d/default.conf,readonly",
                "--mount", f"type=bind,source={landing},target=/usr/share/nginx/html/landing,readonly",
                "--mount", f"type=bind,source={root},target=/etc/nginx/tls,readonly",
                "nginx:alpine",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        cls.addClassCleanup(
            lambda: subprocess.run(["docker", "rm", "--force", cls.name], stdout=subprocess.DEVNULL, check=False)
        )
        for _ in range(30):
            try:
                conn = http.client.HTTPConnection("localhost", HTTP_PORT, timeout=1)
                conn.request("GET", "/")
                conn.getresponse().read()
                conn.close()
                break
            except OSError:
                time.sleep(0.2)

    def _https(self, method: str, path: str):
        ctx = ssl.create_default_context(cafile=str(self.root / "fullchain.pem"))
        conn = http.client.HTTPSConnection("localhost", TLS_PORT, context=ctx, timeout=5)
        conn.request(method, path)
        resp = conn.getresponse()
        headers = {k.lower(): v for k, v in resp.getheaders()}
        body = resp.read()
        conn.close()
        return resp.status, headers, body

    def test_enforcing_csp_header_present_without_report_only(self):
        for path in ("/monitor/1", "/landing/", "/landing/verify.js", "/landing/release-manifest.json", "/landing/ExamGuardian_Setup.exe"):
            with self.subTest(path=path):
                status, headers, body = self._https("GET", path)
                self.assertIn("content-security-policy", headers)
                self.assertIn("script-src 'self'", headers["content-security-policy"])
                self.assertNotIn("content-security-policy-report-only", headers)
                if path == "/landing/":
                    self.assertEqual(status, 200)
                    html = body.decode("utf-8", errors="replace")
                    self.assertIn('src="verify.js"', html)
                    self.assertNotIn("onclick=", html.lower())
                elif path == "/landing/verify.js":
                    self.assertEqual(status, 200)
                    self.assertIn("release-manifest.json", body.decode("utf-8", errors="replace"))

    def test_internal_api_and_ai_violation_ingest_blocked_externally(self):
        for method, path in (
            ("GET", "/api/internal/sessions/1"),
            ("GET", "/api/internal/diagnostics"),
            ("GET", "/API/Internal/Diagnostics"),
            ("POST", "/api/internal/lobby/1"),
            ("POST", "/api/Violations"),
            ("POST", "/api/violations/"),
        ):
            with self.subTest(method=method, path=path):
                status, _, _ = self._https(method, path)
                self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
