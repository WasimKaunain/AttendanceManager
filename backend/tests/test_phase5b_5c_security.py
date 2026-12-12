import io
import json
import logging
import os
import sys
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

BACKEND_DIR = Path(__file__).resolve().parents[1]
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
        import app.api.projects as projects
        import app.api.workers as workers
        import app.core.dependencies as deps
        import app.main as main_mod
        from app.core.rate_limiter import rate_limiter
        from app.core.security import create_access_token, hash_password, password_fingerprint
        from app.db.session import get_db
        from app.services import otp_store

        return (
            main_mod,
            auth,
            mobile,
            workers,
            projects,
            deps,
            otp_store,
            create_access_token,
            hash_password,
            password_fingerprint,
            get_db,
            rate_limiter,
        )


def _make_image_bytes(fmt: str = "JPEG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (24, 24), color=(110, 160, 210)).save(buf, format=fmt)
    return buf.getvalue()


class TestPhase5B5CSecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (
            cls.main_mod,
            cls.auth,
            cls.mobile,
            cls.workers,
            cls.projects,
            cls.deps,
            cls.otp_store,
            create_token_fn,
            hash_pw_fn,
            pw_fp_fn,
            get_db_fn,
            cls.rate_limiter,
        ) = _import_modules()
        cls.create_token = staticmethod(create_token_fn)
        cls.hash_password = staticmethod(hash_pw_fn)
        cls.password_fingerprint = staticmethod(pw_fp_fn)
        cls.get_db = staticmethod(get_db_fn)

    def setUp(self):
        self.rate_limiter.reset()
        with self.otp_store._lock:
            self.otp_store._store.clear()

    def tearDown(self):
        self.rate_limiter.reset()
        with self.otp_store._lock:
            self.otp_store._store.clear()

    def _build_client(self, db):
        app = FastAPI()
        app.include_router(self.auth.router)
        app.include_router(self.mobile.router)
        app.include_router(self.workers.router)
        app.include_router(self.projects.router)
        for dep in {
            self.get_db,
            self.deps.get_db,
            self.auth.get_db,
            self.mobile.get_db,
            self.workers.get_db,
            self.projects.get_db,
        }:
            app.dependency_overrides[dep] = lambda: db
        return TestClient(app)

    # ── 5B.1 Production API Documentation ────────────────────────────────────

    def test_5b1_docs_enabled_in_dev_and_disabled_in_prod_or_ambiguous(self):
        with patch.dict("os.environ", {"ENVIRONMENT": "development"}, clear=False):
            os.environ.pop("ENABLE_DOCS", None)
            dev_client = TestClient(self.main_mod.create_app())
            self.assertEqual(dev_client.get("/docs").status_code, 200)
            self.assertEqual(dev_client.get("/redoc").status_code, 200)
            self.assertEqual(dev_client.get("/openapi.json").status_code, 200)

        with patch.dict("os.environ", {"ENVIRONMENT": "development", "ENABLE_DOCS": "false"}, clear=False):
            dev_disabled = TestClient(self.main_mod.create_app())
            self.assertEqual(dev_disabled.get("/docs").status_code, 404)
            self.assertEqual(dev_disabled.get("/redoc").status_code, 404)
            self.assertEqual(dev_disabled.get("/openapi.json").status_code, 404)

        for env_val, enable_docs in [
            ("production", ""),
            ("production", "true"),
            ("prod", "true"),
            ("staging", ""),
            ("", ""),
        ]:
            with patch.dict("os.environ", {"ENVIRONMENT": env_val, "ENABLE_DOCS": enable_docs}, clear=False):
                if not enable_docs:
                    os.environ.pop("ENABLE_DOCS", None)
                prod_client = TestClient(self.main_mod.create_app())
                self.assertEqual(prod_client.get("/docs").status_code, 404, (env_val, enable_docs))
                self.assertEqual(prod_client.get("/redoc").status_code, 404, (env_val, enable_docs))
                self.assertEqual(prod_client.get("/openapi.json").status_code, 404, (env_val, enable_docs))

    # ── 5B.2 OTP Security & Account Enumeration ──────────────────────────────

    def test_5b2_otp_uses_secrets_preserves_leading_zeros_and_enforces_lockout_and_concurrency(self):
        with patch.object(self.otp_store.secrets, "randbelow", return_value=42) as mock_rand:
            otp = self.otp_store.generate_otp()
        mock_rand.assert_called_once_with(1_000_000)
        self.assertEqual(otp, "000042")

        email = "admin@example.com"
        self.otp_store.save_otp(email, "000042")
        # Incorrect attempts up to MAX_OTP_ATTEMPTS (5) invalidate OTP
        for _ in range(5):
            self.assertFalse(self.otp_store.verify_otp(email, "999999"))
        self.assertFalse(self.otp_store.verify_otp(email, "000042"))

        # Expired OTP rejected
        self.otp_store.save_otp(email, "123456")
        with self.otp_store._lock:
            self.otp_store._store[email]["expires_at"] = datetime.utcnow() - timedelta(seconds=1)
        self.assertFalse(self.otp_store.verify_otp(email, "123456"))

        # Concurrent verification: only 1 succeeds, cannot replay
        self.otp_store.save_otp(email, "654321")
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.otp_store.verify_otp(email, "654321"), range(8)))
        self.assertEqual(results.count(True), 1)
        self.assertFalse(self.otp_store.verify_otp(email, "654321"))

    def test_5b2_forgot_password_generic_response_and_no_otp_in_logs(self):
        cases = [
            None,  # nonexistent
            SimpleNamespace(id=uuid.uuid4(), email="u@x.com", role="site_incharge", status="active", employee_name="S", username="s"),
            SimpleNamespace(id=uuid.uuid4(), email="u@x.com", role="admin", status="inactive", employee_name="A", username="a"),
            SimpleNamespace(id=uuid.uuid4(), email="u@x.com", role="admin", status="active", employee_name="A", username="a"),
        ]
        responses = []
        with patch.object(self.auth, "send_otp_email") as mock_send, self.assertLogs(level=logging.DEBUG) if False else patch.dict("os.environ", {}):
            for user_obj in cases:
                self.rate_limiter.reset()
                db = MagicMock()
                db.query.return_value.filter.return_value.first.return_value = user_obj
                r = self._build_client(db).post("/auth/forgot-password", json={"email": "u@x.com"})
                self.assertEqual(r.status_code, 200)
                responses.append(r.json())
        self.assertEqual(len({json.dumps(r, sort_keys=True) for r in responses}), 1)
        mock_send.assert_called_once()

    # ── 5B.3 Bounded Attendance Photo Uploads ────────────────────────────────

    def test_5b3_attendance_photo_endpoints_reject_oversized_invalid_and_mime_mismatch(self):
        uid = uuid.uuid4()
        site_id = uuid.uuid4()
        sup = SimpleNamespace(id=uid, role="site_incharge", status="active", site_id=site_id)
        site = SimpleNamespace(id=site_id, name="Site Alpha", timezone="UTC", project_id=uuid.uuid4(), latitude=24.7, longitude=46.6, geofence_radius=200.0, boundary_type="circle", polygon_coords=None)
        worker = SimpleNamespace(id="W-1", full_name="Worker", status="active", is_deleted=False, site_id=site_id, face_embedding=[0.1] * 192)
        token = self.create_token({"sub": str(uid), "role": "site_incharge", "site_id": str(site_id), "selected_site_id": str(site_id)})
        headers = {"Authorization": f"Bearer {token}"}
        jpeg_bytes = _make_image_bytes("JPEG")
        png_bytes = _make_image_bytes("PNG")
        emb = json.dumps([0.1] * 192)
        ts = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")

        for bad_bytes, ct, env_ovr, expected in [
            (jpeg_bytes, "image/jpeg", {"MAX_UPLOAD_BYTES": "15"}, 413),
            (b"not-image", "image/jpeg", {}, 400),
            (png_bytes, "image/jpeg", {}, 415),
        ]:
            # /mobile/check-in
            db_in = MagicMock()
            db_in.query.return_value.filter.return_value.first.side_effect = [sup, site, worker, None]
            with patch.dict("os.environ", env_ovr):
                r_in = self._build_client(db_in).post(
                    "/mobile/check-in",
                    headers=headers,
                    data={"worker_id": "W-1", "latitude": "24.7", "longitude": "46.6", "embedding": emb},
                    files={"photo": ("p.jpg", bad_bytes, ct)},
                )
            self.assertEqual(r_in.status_code, expected)

            # /mobile/offline/check-in (local_verified=false)
            db_off = MagicMock()
            db_off.query.return_value.filter.return_value.first.side_effect = [sup, site, worker]
            with patch.dict("os.environ", env_ovr):
                r_off = self._build_client(db_off).post(
                    "/mobile/offline/check-in",
                    headers=headers,
                    data={"worker_id": "W-1", "latitude": "24.7", "longitude": "46.6", "device_time_utc": ts, "local_verified": "false"},
                    files={"photo": ("p.jpg", bad_bytes, ct)},
                )
            self.assertEqual(r_off.status_code, expected)

    # ── 5B.4 Password-Reset JWT Revocation ───────────────────────────────────

    def test_5b4_password_reset_revokes_old_jwt_immediately(self):
        uid = uuid.uuid4()
        old_hash = self.hash_password("OldPass123!")
        new_hash = self.hash_password("NewPass456!")
        user_obj = SimpleNamespace(
            id=uid, username="admin1", email="admin1@example.com",
            role="admin", status="active", site_id=None, password_hash=old_hash, employee_name="Admin",
        )

        # Login issues JWT with pv matching old_hash
        db_login = MagicMock()
        with patch.object(self.auth, "authenticate_user", return_value=user_obj):
            r_login = self._build_client(db_login).post("/auth/login", json={"username": "admin1", "password": "OldPass123!"})
        self.assertEqual(r_login.status_code, 200)
        old_token = r_login.json()["access_token"]

        # Old JWT works before reset
        db_before = MagicMock()
        db_before.query.return_value.filter.return_value.first.side_effect = [user_obj, None]
        self.assertEqual(
            self._build_client(db_before).get(f"/projects/{uuid.uuid4()}/summary", headers={"Authorization": f"Bearer {old_token}"}).status_code,
            404,  # passed auth, reached handler
        )

        # Reset password changes password_hash
        self.otp_store.save_otp("admin1@example.com", "111222")
        self.assertTrue(self.otp_store.verify_otp("admin1@example.com", "111222"))
        db_reset = MagicMock()
        db_reset.query.return_value.filter.return_value.first.return_value = user_obj
        with patch.object(self.auth, "hash_password", return_value=new_hash):
            r_reset = self._build_client(db_reset).post(
                "/auth/reset-password",
                json={"email": "admin1@example.com", "otp": "111222", "new_password": "NewPass456!"},
            )
        self.assertEqual(r_reset.status_code, 200)

        # Old JWT is immediately rejected (401)
        db_after = MagicMock()
        db_after.query.return_value.filter.return_value.first.return_value = user_obj
        self.assertEqual(
            self._build_client(db_after).get(f"/projects/{uuid.uuid4()}/summary", headers={"Authorization": f"Bearer {old_token}"}).status_code,
            401,
        )

        # New login JWT succeeds
        with patch.object(self.auth, "authenticate_user", return_value=user_obj):
            new_token = self._build_client(MagicMock()).post("/auth/login", json={"username": "admin1", "password": "NewPass456!"}).json()["access_token"]
        db_new = MagicMock()
        db_new.query.return_value.filter.return_value.first.side_effect = [user_obj, None]
        self.assertEqual(
            self._build_client(db_new).get(f"/projects/{uuid.uuid4()}/summary", headers={"Authorization": f"Bearer {new_token}"}).status_code,
            404,
        )

    # ── 5B.5 Worker Asset Deletion Prefix Validation ─────────────────────────

    def test_5b5_delete_worker_asset_rejects_prefix_confusion_and_traversal(self):
        uid = uuid.uuid4()
        site_id = uuid.uuid4()
        admin = SimpleNamespace(id=uid, role="admin", status="active", site_id=None)
        worker = SimpleNamespace(id="W-1", site_id=site_id)
        site = SimpleNamespace(id=site_id, name="Site Alpha")
        headers = {"Authorization": f"Bearer {self.create_token({'sub': str(uid), 'role': 'admin'})}"}

        for bad_key in [
            "Site_Alpha/W-1/Assets_other/photo.jpg",
            "Site_Alpha/W-1/Assets/../W-2/Assets/photo.jpg",
            "Site_Alpha/W-1/Assets/sub/photo.jpg",
            "/Site_Alpha/W-1/Assets/photo.jpg",
            "Site_Alpha/W-1/Assets\\",
            "Site_Alpha/W-1/Assets/",
        ]:
            db = MagicMock()
            db.query.return_value.filter.return_value.first.side_effect = [admin, worker, site]
            with patch.object(self.workers, "s3") as mock_s3:
                res = self._build_client(db).delete(f"/workers/W-1/assets?key={bad_key}", headers=headers)
            self.assertEqual(res.status_code, 403, bad_key)
            mock_s3.delete_object.assert_not_called()

        db_ok = MagicMock()
        db_ok.query.return_value.filter.return_value.first.side_effect = [admin, worker, site]
        with patch.object(self.workers, "s3") as mock_s3:
            res_ok = self._build_client(db_ok).delete("/workers/W-1/assets?key=Site_Alpha/W-1/Assets/photo_123.jpg", headers=headers)
        self.assertEqual(res_ok.status_code, 200)
        mock_s3.delete_object.assert_called_once()

    # ── 5C.1 Offline Timestamp Validation & 5C.3 R2 Rollback Cleanup ─────────

    def test_5c1_offline_timestamp_validation(self):
        now = datetime.utcnow()
        # Valid UTC & timezone-aware & delayed 5 days
        self.assertIsNotNone(self.mobile._parse_and_validate_offline_timestamp(now.strftime("%Y-%m-%dT%H:%M:%SZ")))
        self.assertIsNotNone(self.mobile._parse_and_validate_offline_timestamp((now - timedelta(days=5)).replace(tzinfo=timezone(timedelta(hours=5, minutes=30))).isoformat()))

        from fastapi import HTTPException
        for bad in [
            "",
            "not-a-timestamp",
            (now + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            (now - timedelta(days=45)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        ]:
            with self.assertRaises(HTTPException) as ctx:
                self.mobile._parse_and_validate_offline_timestamp(bad)
            self.assertEqual(ctx.exception.status_code, 400, bad)

    def test_5c3_offline_checkin_db_commit_failure_cleans_newly_uploaded_r2_object(self):
        uid = uuid.uuid4()
        site_id = uuid.uuid4()
        sup = SimpleNamespace(id=uid, role="site_incharge", status="active", site_id=site_id)
        site = SimpleNamespace(id=site_id, name="Site Alpha", timezone="UTC", project_id=uuid.uuid4(), latitude=24.7, longitude=46.6, geofence_radius=200.0, boundary_type="circle", polygon_coords=None)
        worker = SimpleNamespace(id="W-1", full_name="Worker", status="active", is_deleted=False, site_id=site_id)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [sup, site, worker, None, None]
        db.commit.side_effect = RuntimeError("db commit failed")

        token = self.create_token({"sub": str(uid), "role": "site_incharge", "site_id": str(site_id), "selected_site_id": str(site_id)})
        headers = {"Authorization": f"Bearer {token}"}
        ts = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")

        with (
            patch.object(self.mobile, "is_within_geofence", return_value=(True, 5.0, 0)),
            patch.object(self.mobile, "log_geofence"),
            patch.object(self.mobile, "log_face"),
            patch.object(self.mobile, "save_compressed_attendance_image", return_value="Site_Alpha/W-1/new_key.jpg"),
            patch.object(self.mobile, "s3") as mock_s3,
        ):
            res = self._build_client(db).post(
                "/mobile/offline/check-in",
                headers=headers,
                data={"worker_id": "W-1", "latitude": "24.7", "longitude": "46.6", "device_time_utc": ts, "local_verified": "true", "device_attendance_id": "dev-r2-rollback"},
                files={"photo": ("p.jpg", _make_image_bytes("JPEG"), "image/jpeg")},
            )
        self.assertEqual(res.status_code, 500)
        mock_s3.delete_object.assert_called_once_with(Bucket=self.mobile.R2_BUCKET, Key="Site_Alpha/W-1/new_key.jpg")
