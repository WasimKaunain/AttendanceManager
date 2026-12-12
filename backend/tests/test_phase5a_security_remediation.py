import io
import json
import os
import sys
import unittest
import uuid
from datetime import datetime, timedelta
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
        import app.api.geocode as geocode
        import app.api.mobile as mobile
        import app.api.projects as projects
        import app.api.sites as sites
        import app.core.dependencies as deps
        from app.core.rate_limiter import rate_limiter
        from app.core.security import create_access_token
        from app.db.session import get_db

        return projects, sites, geocode, mobile, deps, create_access_token, get_db, rate_limiter


def _make_image_bytes(fmt: str = "JPEG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color=(90, 140, 210)).save(buf, format=fmt)
    return buf.getvalue()


class TestPhase5ASecurityRemediation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (
            cls.projects,
            cls.sites,
            cls.geocode,
            cls.mobile,
            cls.deps,
            create_token_fn,
            get_db_fn,
            cls.rate_limiter,
        ) = _import_modules()
        cls.create_token = staticmethod(create_token_fn)
        cls.get_db = staticmethod(get_db_fn)

    def setUp(self):
        self.rate_limiter.reset()

    def tearDown(self):
        self.rate_limiter.reset()

    def _build_client(self, db):
        app = FastAPI()
        app.include_router(self.projects.router)
        app.include_router(self.sites.router)
        app.include_router(self.geocode.router)
        app.include_router(self.mobile.router)
        for dep in {self.get_db, self.deps.get_db, self.projects.get_db, self.sites.get_db, self.mobile.get_db}:
            app.dependency_overrides[dep] = lambda: db
        return TestClient(app)

    def _headers(self, user_id: uuid.UUID, role: str, site_id: uuid.UUID | None = None, expired: bool = False):
        payload = {"sub": str(user_id), "role": role, "name": f"User-{role}"}
        if site_id is not None:
            payload["site_id"] = str(site_id)
            payload["selected_site_id"] = str(site_id)
        delta = timedelta(minutes=-5) if expired else timedelta(minutes=30)
        token = self.create_token(payload, expires_delta=delta)
        return {"Authorization": f"Bearer {token}"}

    # ── 5A.1 Active DB User Validation ────────────────────────────────────────

    def test_5a1_active_admin_and_site_incharge_allowed(self):
        admin_id = uuid.uuid4()
        incharge_id = uuid.uuid4()
        site_id = uuid.uuid4()

        admin_user = SimpleNamespace(id=admin_id, role="admin", status="active", site_id=None, employee_name="Admin")
        db_admin = MagicMock()
        db_admin.query.return_value.filter.return_value.first.return_value = admin_user
        db_admin.query.return_value.filter.return_value.order_by.return_value.all.return_value = []
        res_admin = self._build_client(db_admin).get(
            f"/sites/by-project/{uuid.uuid4()}",
            headers=self._headers(admin_id, "admin"),
        )
        self.assertEqual(res_admin.status_code, 200)

        incharge_user = SimpleNamespace(id=incharge_id, role="site_incharge", status="active", site_id=None, employee_name="Sup")
        site_obj = SimpleNamespace(id=site_id, name="Site A", latitude=24.7, longitude=46.6, geofence_radius=200.0, boundary_type="circle", polygon_coords=None)
        db_inc = MagicMock()
        db_inc.query.return_value.filter.return_value.first.side_effect = [incharge_user, site_obj]
        with patch.object(self.mobile, "is_within_geofence", return_value=(True, 10.0, 0)):
            res_inc = self._build_client(db_inc).post(
                "/mobile/v2/select-site",
                headers=self._headers(incharge_id, "site_incharge"),
                json={"site_id": str(site_id), "latitude": 24.7, "longitude": 46.6},
            )
        self.assertEqual(res_inc.status_code, 200)

    def test_5a1_inactive_deleted_role_changed_expired_invalid_rejected(self):
        uid = uuid.uuid4()
        site_id = uuid.uuid4()
        pid = uuid.uuid4()

        # Inactive admin -> 401
        db_inactive_admin = MagicMock()
        db_inactive_admin.query.return_value.filter.return_value.first.return_value = SimpleNamespace(
            id=uid, role="admin", status="inactive", site_id=None
        )
        self.assertEqual(
            self._build_client(db_inactive_admin).get(f"/projects/{pid}/summary", headers=self._headers(uid, "admin")).status_code,
            401,
        )

        # Inactive site_incharge -> 401
        db_inactive_sup = MagicMock()
        db_inactive_sup.query.return_value.filter.return_value.first.return_value = SimpleNamespace(
            id=uid, role="site_incharge", status="inactive", site_id=site_id
        )
        self.assertEqual(
            self._build_client(db_inactive_sup).get("/mobile/sync/site", headers=self._headers(uid, "site_incharge", site_id=site_id)).status_code,
            401,
        )

        # Deleted user (missing row) -> 401
        db_deleted = MagicMock()
        db_deleted.query.return_value.filter.return_value.first.return_value = None
        self.assertEqual(
            self._build_client(db_deleted).get(f"/projects/{pid}/summary", headers=self._headers(uid, "admin")).status_code,
            401,
        )

        # Role downgraded in DB after JWT issuance -> 403
        db_downgraded = MagicMock()
        db_downgraded.query.return_value.filter.return_value.first.return_value = SimpleNamespace(
            id=uid, role="site_incharge", status="active", site_id=site_id
        )
        self.assertEqual(
            self._build_client(db_downgraded).get(f"/projects/{pid}/summary", headers=self._headers(uid, "admin")).status_code,
            403,
        )

        # Expired & invalid JWT -> 401
        client = self._build_client(MagicMock())
        self.assertEqual(
            client.get(f"/projects/{pid}/summary", headers=self._headers(uid, "admin", expired=True)).status_code,
            401,
        )
        self.assertEqual(
            client.get(f"/projects/{pid}/summary", headers={"Authorization": "Bearer not.a.jwt"}).status_code,
            401,
        )

    # ── 5A.2 Unauthenticated Endpoints Protected ────────────────────────────

    def test_5a2_projects_sites_and_geocode_require_admin_auth(self):
        pid = uuid.uuid4()
        uid = uuid.uuid4()
        routes = [
            ("GET", f"/projects/{pid}/summary"),
            ("GET", f"/sites/by-project/{pid}"),
            ("GET", "/geocode/autocomplete?q=Riyadh"),
            ("GET", "/geocode/place?place_id=abc"),
            ("GET", "/geocode/reverse?lat=24.7&lon=46.6"),
            ("GET", "/geocode/search?q=Riyadh"),
        ]

        # 1. Unauthenticated / invalid / expired -> 401
        client = self._build_client(MagicMock())
        for _, path in routes:
            self.assertEqual(client.get(path).status_code, 401, path)
            self.assertEqual(client.get(path, headers={"Authorization": "Bearer bad"}).status_code, 401, path)
            self.assertEqual(client.get(path, headers=self._headers(uid, "admin", expired=True)).status_code, 401, path)

        # 2. Inactive admin -> 401
        db_inactive = MagicMock()
        db_inactive.query.return_value.filter.return_value.first.return_value = SimpleNamespace(
            id=uid, role="admin", status="inactive", site_id=None
        )
        c_inactive = self._build_client(db_inactive)
        for _, path in routes:
            self.assertEqual(c_inactive.get(path, headers=self._headers(uid, "admin")).status_code, 401, path)

        # 3. site_incharge -> 403
        db_sup = MagicMock()
        db_sup.query.return_value.filter.return_value.first.return_value = SimpleNamespace(
            id=uid, role="site_incharge", status="active", site_id=None
        )
        c_sup = self._build_client(db_sup)
        for _, path in routes:
            self.assertEqual(c_sup.get(path, headers=self._headers(uid, "site_incharge")).status_code, 403, path)

        # 4. Active admin -> 200 (with mocked Google Maps HTTP calls)
        db_admin = MagicMock()
        project_obj = SimpleNamespace(id=pid, name="Proj 1")
        db_admin.query.return_value.filter.return_value.first.side_effect = [
            SimpleNamespace(id=uid, role="admin", status="active", site_id=None),
            project_obj,
            SimpleNamespace(id=uid, role="admin", status="active", site_id=None),
            SimpleNamespace(id=uid, role="admin", status="active", site_id=None),
            SimpleNamespace(id=uid, role="admin", status="active", site_id=None),
            SimpleNamespace(id=uid, role="admin", status="active", site_id=None),
            SimpleNamespace(id=uid, role="admin", status="active", site_id=None),
        ]
        db_admin.query.return_value.filter.return_value.count.return_value = 0
        db_admin.query.return_value.filter.return_value.order_by.return_value.all.return_value = []

        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = {
            "status": "OK",
            "predictions": [{"place_id": "p1", "description": "Riyadh"}],
            "result": {"geometry": {"location": {"lat": 24.7, "lng": 46.6}}, "formatted_address": "Riyadh"},
            "results": [{"formatted_address": "Riyadh", "geometry": {"location": {"lat": 24.7, "lng": 46.6}}}],
        }

        c_admin = self._build_client(db_admin)
        with (
            patch.dict("os.environ", {"GOOGLE_MAPS_API_KEY": "dummy-maps-key"}),
            patch.object(self.geocode.requests, "get", return_value=mock_resp),
        ):
            for _, path in routes:
                r = c_admin.get(path, headers=self._headers(uid, "admin"))
                self.assertEqual(r.status_code, 200, f"{path}: {r.text}")

    # ── 5A.3 POST /mobile/offline/selfie Hardening ───────────────────────────

    def test_5a3_offline_selfie_validation_ownership_and_cleanup(self):
        uid = uuid.uuid4()
        site_a = uuid.uuid4()
        site_b = uuid.uuid4()
        att_id = uuid.uuid4()
        sup_user = SimpleNamespace(id=uid, role="site_incharge", status="active", site_id=site_a)
        site_obj = SimpleNamespace(id=site_a, name="Site Alpha", timezone="UTC", project_id=uuid.uuid4())
        jpeg_bytes = _make_image_bytes("JPEG")
        png_bytes = _make_image_bytes("PNG")
        headers = self._headers(uid, "site_incharge", site_id=site_a)

        # Cross-site attendance record -> 403
        cross_record = SimpleNamespace(id=att_id, worker_id="W-1", check_in_site_id=site_b, check_out_site_id=site_b)
        db_cross = MagicMock()
        db_cross.query.return_value.filter.return_value.first.side_effect = [sup_user, site_obj, cross_record]
        r_cross = self._build_client(db_cross).post(
            "/mobile/offline/selfie",
            headers=headers,
            data={"attendance_id": str(att_id), "mode": "Checkin"},
            files={"photo": ("s.jpg", jpeg_bytes, "image/jpeg")},
        )
        self.assertEqual(r_cross.status_code, 403)

        # Oversized / invalid / MIME mismatch -> 413 / 400 / 415
        own_record = SimpleNamespace(
            id=att_id, worker_id="W-1", check_in_site_id=site_a, check_out_site_id=site_a,
            check_in_selfie_url=None, check_out_selfie_url=None,
        )
        for bad_bytes, ct, env_override, expected in [
            (jpeg_bytes, "image/jpeg", {"MAX_UPLOAD_BYTES": "20"}, 413),
            (b"not-an-image", "image/jpeg", {}, 400),
            (png_bytes, "image/jpeg", {}, 415),
        ]:
            db_bad = MagicMock()
            db_bad.query.return_value.filter.return_value.first.side_effect = [sup_user, site_obj, own_record]
            with patch.dict("os.environ", env_override):
                res = self._build_client(db_bad).post(
                    "/mobile/offline/selfie",
                    headers=headers,
                    data={"attendance_id": str(att_id), "mode": "Checkin"},
                    files={"photo": ("s.jpg", bad_bytes, ct)},
                )
            self.assertEqual(res.status_code, expected)

        # R2 failure cleans temp file
        fixed_uuid = uuid.UUID("44444444-4444-4444-4444-444444444444")
        db_r2_fail = MagicMock()
        db_r2_fail.query.return_value.filter.return_value.first.side_effect = [sup_user, site_obj, own_record]
        with (
            patch.object(self.mobile.uuid, "uuid4", return_value=fixed_uuid),
            patch.object(self.mobile, "save_compressed_attendance_image", side_effect=RuntimeError("r2 down")),
        ):
            with self.assertRaises(RuntimeError):
                self._build_client(db_r2_fail).post(
                    "/mobile/offline/selfie",
                    headers=headers,
                    data={"attendance_id": str(att_id), "mode": "Checkin"},
                    files={"photo": ("s.jpg", jpeg_bytes, "image/jpeg")},
                )
        self.assertFalse(os.path.exists(f"/tmp/{fixed_uuid}.jpg"))

        # DB failure cleans temp file & deletes orphaned R2 key
        db_commit_fail = MagicMock()
        db_commit_fail.query.return_value.filter.return_value.first.side_effect = [sup_user, site_obj, own_record]
        db_commit_fail.commit.side_effect = RuntimeError("db down")
        with (
            patch.object(self.mobile.uuid, "uuid4", return_value=fixed_uuid),
            patch.object(self.mobile, "save_compressed_attendance_image", return_value="Site_Alpha/W-1/selfie.jpg"),
            patch.object(self.mobile, "s3") as mock_s3,
        ):
            r_dbfail = self._build_client(db_commit_fail).post(
                "/mobile/offline/selfie",
                headers=headers,
                data={"attendance_id": str(att_id), "mode": "Checkout"},
                files={"photo": ("s.jpg", jpeg_bytes, "image/jpeg")},
            )
        self.assertEqual(r_dbfail.status_code, 500)
        self.assertFalse(os.path.exists(f"/tmp/{fixed_uuid}.jpg"))
        mock_s3.delete_object.assert_called_once()

        # Valid checkin selfie updates only check_in_selfie_url
        own_record.check_in_selfie_url = None
        own_record.check_out_selfie_url = "keep-me.jpg"
        db_ok = MagicMock()
        db_ok.query.return_value.filter.return_value.first.side_effect = [sup_user, site_obj, own_record]
        with patch.object(self.mobile, "save_compressed_attendance_image", return_value="Site_Alpha/W-1/in.jpg"):
            r_ok = self._build_client(db_ok).post(
                "/mobile/offline/selfie",
                headers=headers,
                data={"attendance_id": str(att_id), "mode": "Checkin"},
                files={"photo": ("s.jpg", jpeg_bytes, "image/jpeg")},
            )
        self.assertEqual(r_ok.status_code, 200)
        self.assertEqual(own_record.check_in_selfie_url, "Site_Alpha/W-1/in.jpg")
        self.assertEqual(own_record.check_out_selfie_url, "keep-me.jpg")

    # ── 5A.4 Active-Worker Checks on Online Endpoints ─────────────────────────

    def test_5a4_online_check_in_check_out_and_enroll_reject_inactive_and_deleted_workers(self):
        uid = uuid.uuid4()
        site_id = uuid.uuid4()
        sup_user = SimpleNamespace(id=uid, role="site_incharge", status="active", site_id=site_id)
        site_obj = SimpleNamespace(id=site_id, name="Site Alpha", timezone="UTC", project_id=uuid.uuid4())
        headers = self._headers(uid, "site_incharge", site_id=site_id)
        jpeg_bytes = _make_image_bytes("JPEG")
        emb = json.dumps([0.1] * 192)

        for bad_worker in [
            SimpleNamespace(id="W-INACT", full_name="Inact", status="inactive", is_deleted=False, site_id=site_id, face_embedding=[0.1] * 192),
            SimpleNamespace(id="W-DEL", full_name="Del", status="active", is_deleted=True, site_id=site_id, face_embedding=[0.1] * 192),
        ]:
            # check-in -> 403
            db_in = MagicMock()
            db_in.query.return_value.filter.return_value.first.side_effect = [sup_user, site_obj, bad_worker]
            r_in = self._build_client(db_in).post(
                "/mobile/check-in",
                headers=headers,
                data={"worker_id": bad_worker.id, "latitude": "24.7", "longitude": "46.6", "embedding": emb},
                files={"photo": ("p.jpg", jpeg_bytes, "image/jpeg")},
            )
            self.assertEqual(r_in.status_code, 403)

            # check-out -> 403
            db_out = MagicMock()
            db_out.query.return_value.filter.return_value.first.side_effect = [sup_user, site_obj, bad_worker]
            r_out = self._build_client(db_out).post(
                "/mobile/check-out",
                headers=headers,
                data={"worker_id": bad_worker.id, "latitude": "24.7", "longitude": "46.6", "embedding": emb},
                files={"photo": ("p.jpg", jpeg_bytes, "image/jpeg")},
            )
            self.assertEqual(r_out.status_code, 403)

            # enroll-face -> 403
            db_enr = MagicMock()
            db_enr.query.return_value.filter.return_value.first.side_effect = [sup_user, bad_worker]
            r_enr = self._build_client(db_enr).post(
                f"/mobile/enroll-face/{bad_worker.id}",
                headers=headers,
                data={"embedding": emb},
                files={"photo": ("p.jpg", jpeg_bytes, "image/jpeg")},
            )
            self.assertEqual(r_enr.status_code, 403)
