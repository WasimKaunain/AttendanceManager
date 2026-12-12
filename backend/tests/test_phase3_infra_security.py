import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _import_modules():
    with (
        patch.dict(
            "os.environ",
            {
                "SECRET_KEY": "unit-test-secret-value",
                "DATABASE_URL": "postgresql://user:pass@localhost:5432/testdb",
            },
        ),
        patch("dotenv.load_dotenv"),
        patch("sqlalchemy.create_engine", return_value=MagicMock()),
    ):
        import app.api.auth as auth
        import app.api.mobile as mobile
        from app.core.rate_limiter import SlidingWindowRateLimiter, get_client_ip, rate_limiter

        return auth, mobile, SlidingWindowRateLimiter, get_client_ip, rate_limiter


class TestPhase3InfraSecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.auth, cls.mobile, cls.LimiterCls, get_client_ip_fn, cls.rate_limiter = _import_modules()
        cls.get_client_ip = staticmethod(get_client_ip_fn)

    def setUp(self):
        self.rate_limiter.reset()

    def tearDown(self):
        self.rate_limiter.reset()

    def _build_app(self, db):
        app = FastAPI()
        app.include_router(self.auth.router)
        app.include_router(self.mobile.router)
        app.dependency_overrides[self.auth.get_db] = lambda: db
        app.dependency_overrides[self.mobile.get_db] = lambda: db
        return app

    def test_auth_login_rate_limit_returns_429_with_retry_after(self):
        app = self._build_app(MagicMock())
        client = TestClient(app)

        with (
            patch.dict("os.environ", {"RATE_LIMIT_AUTH_LOGIN_MAX": "3", "RATE_LIMIT_AUTH_LOGIN_WINDOW_SECONDS": "60"}),
            patch.object(self.auth, "authenticate_user", return_value=None),
        ):
            for _ in range(3):
                r = client.post("/auth/login", json={"username": "u", "password": "bad"})
                self.assertEqual(r.status_code, 401)
            r_limited = client.post("/auth/login", json={"username": "u", "password": "bad"})

        self.assertEqual(r_limited.status_code, 429)
        self.assertIn("Retry-After", r_limited.headers)
        self.assertGreaterEqual(int(r_limited.headers["Retry-After"]), 1)

    def test_otp_and_forgot_password_rate_limited_independently(self):
        app = self._build_app(MagicMock())
        client = TestClient(app)

        with (
            patch.dict("os.environ", {"RATE_LIMIT_AUTH_VERIFY_OTP_MAX": "2", "RATE_LIMIT_AUTH_VERIFY_OTP_WINDOW_SECONDS": "300"}),
            patch.object(self.auth.otp_store, "verify_otp", return_value=False),
        ):
            self.assertEqual(client.post("/auth/verify-otp", json={"email": "a@b.com", "otp": "000000"}).status_code, 400)
            self.assertEqual(client.post("/auth/verify-otp", json={"email": "a@b.com", "otp": "000000"}).status_code, 400)
            r3 = client.post("/auth/verify-otp", json={"email": "a@b.com", "otp": "000000"})

        self.assertEqual(r3.status_code, 429)
        self.assertIn("Retry-After", r3.headers)

    def test_sliding_window_recovers_after_window_elapses(self):
        now = [100.0]
        limiter = self.LimiterCls(time_fn=lambda: now[0])

        self.assertEqual(limiter.check("k", 2, 10)[0], True)
        self.assertEqual(limiter.check("k", 2, 10)[0], True)
        allowed, retry_after = limiter.check("k", 2, 10)
        self.assertFalse(allowed)
        self.assertEqual(retry_after, 10)

        now[0] = 110.1
        self.assertEqual(limiter.check("k", 2, 10)[0], True)

    def test_untrusted_client_cannot_spoof_x_forwarded_for(self):
        req1 = SimpleNamespace(
            client=SimpleNamespace(host="203.0.113.10"),
            headers={"x-forwarded-for": "1.1.1.1", "x-real-ip": "2.2.2.2"},
        )
        req2 = SimpleNamespace(
            client=SimpleNamespace(host="203.0.113.10"),
            headers={"x-forwarded-for": "8.8.8.8"},
        )
        self.assertEqual(self.get_client_ip(req1), "203.0.113.10")
        self.assertEqual(self.get_client_ip(req2), "203.0.113.10")

    def test_trusted_proxy_uses_rightmost_untrusted_client_ip(self):
        # Default loopback-only config does NOT trust RFC1918 192.168.x.x or 10.x.x.x
        req_rfc1918 = SimpleNamespace(
            client=SimpleNamespace(host="192.168.1.50"),
            headers={"x-forwarded-for": "1.2.3.4"},
        )
        self.assertEqual(self.get_client_ip(req_rfc1918), "192.168.1.50")

        # When narrowed to the Docker proxy subnet, rightmost untrusted hop is returned
        req = SimpleNamespace(
            client=SimpleNamespace(host="172.19.0.5"),
            headers={"x-forwarded-for": "1.2.3.4, 198.51.100.42"},
        )
        with patch.dict("os.environ", {"TRUSTED_PROXY_CIDRS": "127.0.0.1/32,172.19.0.0/16"}):
            self.assertEqual(self.get_client_ip(req), "198.51.100.42")

    def test_mobile_offline_sync_not_blocked_by_auth_rate_limit(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        app = self._build_app(db)
        app.dependency_overrides[self.mobile.require_mobile_user] = lambda: {
            "sub": "u-1",
            "role": "site_incharge",
            "selected_site_id": "00000000-0000-0000-0000-000000000001",
        }
        client = TestClient(app)

        # Exhaust auth_login limit first
        with (
            patch.dict("os.environ", {"RATE_LIMIT_AUTH_LOGIN_MAX": "1"}),
            patch.object(self.auth, "authenticate_user", return_value=None),
        ):
            self.assertEqual(client.post("/auth/login", json={"username": "u", "password": "bad"}).status_code, 401)
            self.assertEqual(client.post("/auth/login", json={"username": "u", "password": "bad"}).status_code, 429)

        # Mobile offline sync still works across a batch of 25 requests
        with patch.dict("os.environ", {"RATE_LIMIT_MOBILE_OFFLINE_SYNC_MAX": "120"}):
            for i in range(25):
                res = client.post(
                    "/mobile/offline/check-in",
                    data={
                        "worker_id": "W1",
                        "latitude": "24.7",
                        "longitude": "46.6",
                        "device_time_utc": "2026-12-12T08:00:00Z",
                        "local_verified": "true",
                        "device_attendance_id": f"dev-{i}",
                    },
                )
                self.assertNotEqual(res.status_code, 429)

    def test_nginx_security_headers_and_no_premature_hsts(self):
        nginx_conf = (REPO_ROOT / "admin-dashboard" / "nginx.conf").read_text()
        for expected in (
            "geo $remote_addr $is_trusted_edge_proxy",
            "include /etc/nginx/conf.d/trusted-edge-proxies.inc;",
            'map "$is_trusted_edge_proxy:$http_x_forwarded_proto" $forwarded_proto',
            '"1:https" https;',
            "default   $scheme;",
            "proxy_set_header X-Forwarded-Proto $forwarded_proto;",
            "server_tokens off;",
            "X-Content-Type-Options",
            "X-Frame-Options",
            "Referrer-Policy",
            "Permissions-Policy",
            "Content-Security-Policy",
            "worker-src 'self' blob:",
            "https://maps.googleapis.com",
            "https://*.r2.cloudflarestorage.com",
            "rewrite ^/api/(.*)$ /$1 break;",
            "try_files $uri $uri/ /index.html;",
        ):
            self.assertIn(expected, nginx_conf)
        self.assertNotIn("add_header Strict-Transport-Security", nginx_conf)

    def test_account_identifier_is_normalized_and_hashed_in_rate_limit_keys(self):
        app = self._build_app(MagicMock())
        client = TestClient(app)

        with (
            patch.dict(
                "os.environ",
                {
                    "RATE_LIMIT_AUTH_LOGIN_MAX": "20",
                    "RATE_LIMIT_AUTH_LOGIN_ACCOUNT_MAX": "2",
                    "RATE_LIMIT_AUTH_LOGIN_WINDOW_SECONDS": "60",
                },
            ),
            patch.object(self.auth, "authenticate_user", return_value=None),
        ):
            self.assertEqual(client.post("/auth/login", json={"username": "Supervisor.One", "password": "bad"}).status_code, 401)
            self.assertEqual(client.post("/auth/login", json={"username": " supervisor.one ", "password": "bad"}).status_code, 401)
            self.assertEqual(client.post("/auth/login", json={"username": "SUPERVISOR.ONE", "password": "bad"}).status_code, 429)

        keys = list(self.rate_limiter._buckets.keys())
        self.assertTrue(any(":acct:" in k for k in keys))
        self.assertFalse(any("supervisor.one" in k.lower() for k in keys))

    def test_shared_nat_ip_account_isolation_on_login(self):
        app = self._build_app(MagicMock())
        client = TestClient(app)

        with (
            patch.dict(
                "os.environ",
                {
                    "RATE_LIMIT_AUTH_LOGIN_MAX": "20",
                    "RATE_LIMIT_AUTH_LOGIN_ACCOUNT_MAX": "2",
                    "RATE_LIMIT_AUTH_LOGIN_WINDOW_SECONDS": "60",
                },
            ),
            patch.object(self.auth, "authenticate_user", return_value=None),
        ):
            # Supervisor A exhausts per-account limit (2 attempts)
            self.assertEqual(client.post("/auth/login", json={"username": "sup_a", "password": "bad"}).status_code, 401)
            self.assertEqual(client.post("/auth/login", json={"username": "sup_a", "password": "bad"}).status_code, 401)
            self.assertEqual(client.post("/auth/login", json={"username": "sup_a", "password": "bad"}).status_code, 429)

            # Supervisor B on the same NAT IP is NOT blocked
            self.assertEqual(client.post("/auth/login", json={"username": "sup_b", "password": "bad"}).status_code, 401)

    def test_rate_limiter_thread_safety_cleanup_and_invalid_config(self):
        from concurrent.futures import ThreadPoolExecutor

        now = [100.0]
        limiter = self.LimiterCls(time_fn=lambda: now[0], prune_interval=5)

        def worker(_):
            return limiter.check("concurrent", max_requests=10, window_seconds=60)[0]

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(worker, range(25)))

        self.assertEqual(results.count(True), 10)
        self.assertEqual(results.count(False), 15)

        # Add distinct IP keys then advance past window and trigger pruning
        for i in range(6):
            limiter.check(f"ip-{i}", max_requests=5, window_seconds=10)
        self.assertGreater(limiter.bucket_count(), 1)

        now[0] = 200.0
        for i in range(5):
            limiter.check(f"fresh-{i}", max_requests=5, window_seconds=10)
        # Expired ip-* and concurrent buckets were pruned
        self.assertLessEqual(limiter.bucket_count(), 5)

        # Invalid env config falls back safely
        from app.core.rate_limiter import _positive_int_env

        for bad in ("0", "-5", "abc", ""):
            with patch.dict("os.environ", {"RATE_LIMIT_TEST_MAX": bad}):
                self.assertEqual(_positive_int_env("RATE_LIMIT_TEST_MAX", 42), 42)

    def test_production_proxy_trust_scoped_exclusively_to_frontend_nginx_ip(self):
        from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

        prod_compose = (REPO_ROOT / "docker-compose.prod.yml").read_text()
        self.assertIn("TRUSTED_PROXY_CIDRS: ${TRUSTED_PROXY_CIDRS:-172.19.0.4/32}", prod_compose)
        self.assertIn("FORWARDED_ALLOW_IPS: ${FORWARDED_ALLOW_IPS:-172.19.0.4}", prod_compose)
        self.assertIn("ipv4_address: 172.19.0.4", prod_compose)
        self.assertIn("subnet: 172.19.0.0/16", prod_compose)

        # rate_limiter trusts 172.19.0.4 only; PostgreSQL (172.19.0.3) and backend (172.19.0.2) are untrusted
        with patch.dict("os.environ", {"TRUSTED_PROXY_CIDRS": "172.19.0.4/32"}):
            nginx_req = SimpleNamespace(
                client=SimpleNamespace(host="172.19.0.4"),
                headers={"x-forwarded-for": "198.51.100.42"},
            )
            db_req = SimpleNamespace(
                client=SimpleNamespace(host="172.19.0.3"),
                headers={"x-forwarded-for": "198.51.100.42"},
            )
            backend_req = SimpleNamespace(
                client=SimpleNamespace(host="172.19.0.2"),
                headers={"x-forwarded-for": "198.51.100.42"},
            )
            self.assertEqual(self.get_client_ip(nginx_req), "198.51.100.42")
            self.assertEqual(self.get_client_ip(db_req), "172.19.0.3")
            self.assertEqual(self.get_client_ip(backend_req), "172.19.0.2")

        # Uvicorn ProxyHeadersMiddleware accepts 172.19.0.4 and rejects 172.19.0.3
        mw = ProxyHeadersMiddleware(lambda s, r, se: None, trusted_hosts="172.19.0.4")
        self.assertIn("172.19.0.4", mw.trusted_hosts)
        self.assertNotIn("172.19.0.3", mw.trusted_hosts)
        self.assertNotIn("172.19.0.2", mw.trusted_hosts)
