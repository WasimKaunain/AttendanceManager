import io
import json
import sys
import unittest
import uuid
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
        import app.api.mobile as mobile
        import app.api.workers as workers
        from app.core.security import create_access_token

        return workers, mobile, create_access_token


def _make_image_bytes(fmt: str = "JPEG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color=(120, 180, 200)).save(buf, format=fmt)
    return buf.getvalue()


class TestPhase1SecurityRemediation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workers, cls.mobile, create_token_fn = _import_modules()
        cls.create_token = staticmethod(create_token_fn)

    def _build_client(self, db):
        app = FastAPI()
        app.include_router(self.workers.router)
        app.include_router(self.mobile.router)
        app.dependency_overrides[self.workers.get_db] = lambda: db
        app.dependency_overrides[self.mobile.get_db] = lambda: db
        return TestClient(app)

    def _auth_header(self, role: str, site_id: uuid.UUID | None = None) -> dict[str, str]:
        payload = {"sub": str(uuid.uuid4()), "role": role, "name": "Test User"}
        if site_id is not None:
            payload["site_id"] = str(site_id)
            payload["selected_site_id"] = str(site_id)
        token = self.create_token(payload)
        return {"Authorization": f"Bearer {token}"}

    # ── 1. Authentication (401) ──────────────────────────────────────────────

    def test_unauthenticated_requests_return_401(self):
        client = self._build_client(MagicMock())

        r_photo = client.get("/workers/W-1/photo")
        r_tpl = client.get("/workers/template-excel")
        r_bulk = client.post("/workers/bulk-validate", json={"rows": []})

        self.assertEqual(r_photo.status_code, 401)
        self.assertEqual(r_tpl.status_code, 401)
        self.assertEqual(r_bulk.status_code, 401)

    # ── 2. Authorization (403) & Cross-Site Isolation ────────────────────────

    def test_site_incharge_forbidden_on_admin_only_worker_endpoints(self):
        site_a = uuid.uuid4()
        uid = uuid.uuid4()
        incharge = SimpleNamespace(id=uid, role="site_incharge", status="active", site_id=site_a, employee_name="Incharge")
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = incharge
        client = self._build_client(db)
        token = self.create_token({"sub": str(uid), "role": "site_incharge", "site_id": str(site_a), "selected_site_id": str(site_a)})
        headers = {"Authorization": f"Bearer {token}"}

        r_tpl = client.get("/workers/template-excel", headers=headers)
        r_bulk = client.post("/workers/bulk-validate", json={"rows": []}, headers=headers)

        self.assertEqual(r_tpl.status_code, 403)
        self.assertEqual(r_bulk.status_code, 403)

    def test_cross_site_worker_photo_denied_without_presigned_url(self):
        site_a = uuid.uuid4()
        site_b = uuid.uuid4()
        uid = uuid.uuid4()
        db_user = SimpleNamespace(id=uid, role="site_incharge", status="active", site_id=site_a, employee_name="Incharge A")
        worker_b = SimpleNamespace(id="W-B", site_id=site_b, photo_url="SiteB/W-B/Assets/profile.jpg")
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [db_user, worker_b]

        client = self._build_client(db)
        token = self.create_token({"sub": str(uid), "role": "site_incharge", "site_id": str(site_a), "selected_site_id": str(site_a)})
        headers = {"Authorization": f"Bearer {token}"}

        with patch.object(self.workers, "generate_presigned_download_url") as mock_presign:
            res = client.get("/workers/W-B/photo", headers=headers)

        self.assertEqual(res.status_code, 403)
        mock_presign.assert_not_called()

    def test_same_site_incharge_and_admin_can_fetch_worker_photo(self):
        site_a = uuid.uuid4()
        worker_a = SimpleNamespace(id="W-A", site_id=site_a, photo_url="SiteA/W-A/Assets/profile.jpg")

        for role in ("site_incharge", "admin"):
            uid = uuid.uuid4()
            db_user = SimpleNamespace(
                id=uid,
                role=role,
                status="active",
                site_id=site_a if role == "site_incharge" else None,
                employee_name="Test User",
            )
            db = MagicMock()
            db.query.return_value.filter.return_value.first.side_effect = [db_user, worker_a]
            client = self._build_client(db)
            token_payload = {"sub": str(uid), "role": role, "name": "Test User"}
            if role == "site_incharge":
                token_payload["site_id"] = str(site_a)
                token_payload["selected_site_id"] = str(site_a)
            headers = {"Authorization": f"Bearer {self.create_token(token_payload)}"}

            with (
                patch.object(self.workers, "resolve_worker_profile_photo_key", return_value="SiteA/W-A/Assets/profile.jpg"),
                patch.object(self.workers, "generate_presigned_download_url", return_value="https://r2.example/signed"),
            ):
                res = client.get("/workers/W-A/photo", headers=headers)

            self.assertEqual(res.status_code, 200, res.text)
            self.assertEqual(res.json()["url"], "https://r2.example/signed")

    def test_inactive_user_cannot_access_worker_photo(self):
        site_a = uuid.uuid4()
        uid = uuid.uuid4()
        inactive_user = SimpleNamespace(id=uid, role="site_incharge", status="inactive", site_id=site_a)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = inactive_user

        client = self._build_client(db)
        token = self.create_token({"sub": str(uid), "role": "site_incharge", "site_id": str(site_a)})
        with patch.object(self.workers, "generate_presigned_download_url") as mock_presign:
            res = client.get("/workers/W-A/photo", headers={"Authorization": f"Bearer {token}"})

        self.assertEqual(res.status_code, 401)
        mock_presign.assert_not_called()

    def test_reassigned_site_incharge_cannot_access_former_site_with_old_jwt(self):
        site_a = uuid.uuid4()
        site_b = uuid.uuid4()
        uid = uuid.uuid4()
        reassigned_user = SimpleNamespace(id=uid, role="site_incharge", status="active", site_id=site_b)
        worker_a = SimpleNamespace(id="W-A", site_id=site_a, photo_url="SiteA/W-A/Assets/profile.jpg")
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [reassigned_user, worker_a]

        client = self._build_client(db)
        old_token = self.create_token({"sub": str(uid), "role": "site_incharge", "site_id": str(site_a), "selected_site_id": str(site_a)})
        with patch.object(self.workers, "generate_presigned_download_url") as mock_presign:
            res = client.get("/workers/W-A/photo", headers={"Authorization": f"Bearer {old_token}"})

        self.assertEqual(res.status_code, 403)
        mock_presign.assert_not_called()

    def test_assigned_site_incharge_cannot_select_unassigned_site_via_v2_select_site(self):
        site_a = uuid.uuid4()
        site_b = uuid.uuid4()
        uid = uuid.uuid4()
        assigned_user = SimpleNamespace(id=uid, role="site_incharge", status="active", site_id=site_a, employee_name="Incharge A")
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = assigned_user

        client = self._build_client(db)
        token = self.create_token({"sub": str(uid), "role": "site_incharge"})
        with patch.object(self.mobile, "is_within_geofence", return_value=(True, 5.0, 0)):
            res = client.post(
                "/mobile/v2/select-site",
                headers={"Authorization": f"Bearer {token}"},
                json={"site_id": str(site_b), "latitude": 24.7, "longitude": 46.6},
            )

        self.assertEqual(res.status_code, 403)

    def test_unassigned_v2_site_incharge_can_select_multiple_sites(self):
        site_a = SimpleNamespace(id=uuid.uuid4(), name="Site A", latitude=24.7, longitude=46.6, geofence_radius=200.0, boundary_type="circle", polygon_coords=None)
        site_b = SimpleNamespace(id=uuid.uuid4(), name="Site B", latitude=24.8, longitude=46.7, geofence_radius=200.0, boundary_type="circle", polygon_coords=None)
        uid = uuid.uuid4()
        roaming_user = SimpleNamespace(id=uid, role="site_incharge", status="active", site_id=None, employee_name="Roaming Incharge")

        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [roaming_user, site_a, roaming_user, site_b]
        client = self._build_client(db)
        token = self.create_token({"sub": str(uid), "role": "site_incharge"})

        with patch.object(self.mobile, "is_within_geofence", return_value=(True, 5.0, 0)):
            r_a = client.post(
                "/mobile/v2/select-site",
                headers={"Authorization": f"Bearer {token}"},
                json={"site_id": str(site_a.id), "latitude": 24.7, "longitude": 46.6},
            )
            r_b = client.post(
                "/mobile/v2/select-site",
                headers={"Authorization": f"Bearer {token}"},
                json={"site_id": str(site_b.id), "latitude": 24.8, "longitude": 46.7},
            )

        self.assertEqual(r_a.status_code, 200, r_a.text)
        self.assertEqual(r_a.json()["selected_site_id"], str(site_a.id))
        self.assertEqual(r_b.status_code, 200, r_b.text)
        self.assertEqual(r_b.json()["selected_site_id"], str(site_b.id))

    # ── 3. Authorized Template & Bulk Validate ───────────────────────────────

    def test_admin_can_download_template_and_bulk_validate(self):
        db = MagicMock()
        db = MagicMock()
        admin_user = SimpleNamespace(id=uuid.uuid4(), role="admin", status="active", site_id=None, employee_name="Admin")
        db.query.return_value.filter.return_value.first.return_value = admin_user
        db.query.return_value.filter.return_value.order_by.return_value.all.return_value = []
        db.query.return_value.filter.return_value.all.return_value = []
        client = self._build_client(db)
        token = self.create_token({"sub": str(admin_user.id), "role": "admin", "name": "Admin"})
        headers = {"Authorization": f"Bearer {token}"}

        r_tpl = client.get("/workers/template-excel", headers=headers)
        self.assertEqual(r_tpl.status_code, 200)
        self.assertIn("spreadsheetml", r_tpl.headers.get("content-type", ""))

        r_bulk = client.post("/workers/bulk-validate", json={"rows": []}, headers=headers)
        self.assertEqual(r_bulk.status_code, 200)
        self.assertEqual(r_bulk.json()["valid"], [])
        self.assertEqual(r_bulk.json()["invalid"], [])

    # ── 4. Upload Validation (Size, Content, MIME, Safe Filename) ────────────

    def test_oversized_upload_rejected_on_asset_and_enroll(self):
        site = SimpleNamespace(id=uuid.uuid4(), name="Site Alpha", timezone="UTC")
        worker = SimpleNamespace(id="W-1", full_name="Worker One", site_id=site.id)
        admin_user = SimpleNamespace(id=uuid.uuid4(), role="admin", status="active", site_id=None, employee_name="Admin")
        db = MagicMock()
        # Each request first validates active DB user, then worker/site
        db.query.return_value.filter.return_value.first.side_effect = [admin_user, worker, admin_user, worker, site]

        client = self._build_client(db)
        token = self.create_token({"sub": str(admin_user.id), "role": "admin", "site_id": str(site.id), "selected_site_id": str(site.id)})
        headers = {"Authorization": f"Bearer {token}"}
        jpeg_bytes = _make_image_bytes("JPEG")
        embedding_json = json.dumps([0.1] * 192)

        with (
            patch.dict("os.environ", {"MAX_UPLOAD_BYTES": "50"}),
            patch.object(self.workers, "upload_file_to_r2") as mock_w_r2,
            patch.object(self.mobile, "upload_file_to_r2") as mock_m_r2,
        ):
            r_asset = client.post(
                "/workers/W-1/assets",
                headers=headers,
                files={"file": ("photo.jpg", jpeg_bytes, "image/jpeg")},
            )
            r_enroll = client.post(
                "/mobile/enroll-face/W-1",
                headers=headers,
                data={"embedding": embedding_json},
                files={"photo": ("selfie.jpg", jpeg_bytes, "image/jpeg")},
            )

        self.assertEqual(r_asset.status_code, 413)
        self.assertEqual(r_enroll.status_code, 413)
        mock_w_r2.assert_not_called()
        mock_m_r2.assert_not_called()

    def test_invalid_and_unsupported_image_content_rejected(self):
        site = SimpleNamespace(id=uuid.uuid4(), name="Site Alpha", timezone="UTC")
        worker = SimpleNamespace(id="W-1", full_name="Worker One", site_id=site.id)
        admin_user = SimpleNamespace(id=uuid.uuid4(), role="admin", status="active", site_id=None, employee_name="Admin")
        token = self.create_token({"sub": str(admin_user.id), "role": "admin", "site_id": str(site.id), "selected_site_id": str(site.id)})
        headers = {"Authorization": f"Bearer {token}"}
        embedding_json = json.dumps([0.1] * 192)
        bmp_bytes = _make_image_bytes("BMP")

        # Spoofed extension + Content-Type with non-image bytes -> 400
        db1 = MagicMock()
        db1.query.return_value.filter.return_value.first.side_effect = [admin_user, worker, admin_user, worker, site]
        client1 = self._build_client(db1)
        with (
            patch.object(self.workers, "upload_file_to_r2") as mock_w_r2,
            patch.object(self.mobile, "upload_file_to_r2") as mock_m_r2,
        ):
            r_asset_bad = client1.post(
                "/workers/W-1/assets",
                headers=headers,
                files={"file": ("../../evil.jpg", b"not-an-image", "image/jpeg")},
            )
            r_enroll_bad = client1.post(
                "/mobile/enroll-face/W-1",
                headers=headers,
                data={"embedding": embedding_json},
                files={"photo": ("fake.jpg", b"not-an-image", "image/jpeg")},
            )

        self.assertEqual(r_asset_bad.status_code, 400)
        self.assertEqual(r_enroll_bad.status_code, 400)
        mock_w_r2.assert_not_called()
        mock_m_r2.assert_not_called()

        # Disallowed image format (BMP) -> 415
        db2 = MagicMock()
        db2.query.return_value.filter.return_value.first.side_effect = [admin_user, worker]
        client2 = self._build_client(db2)
        with patch.object(self.workers, "upload_file_to_r2") as mock_w_r2_bmp:
            r_bmp = client2.post(
                "/workers/W-1/assets",
                headers=headers,
                files={"file": ("photo.bmp", bmp_bytes, "image/jpeg")},
            )

        self.assertEqual(r_bmp.status_code, 415)
        mock_w_r2_bmp.assert_not_called()

    def test_valid_jpeg_and_png_uploads_succeed_with_safe_keys(self):
        site = SimpleNamespace(id=uuid.uuid4(), name="Site Alpha", timezone="UTC")
        worker = SimpleNamespace(id="W-1", full_name="Worker One", site_id=site.id)
        admin_user = SimpleNamespace(id=uuid.uuid4(), role="admin", status="active", site_id=None, employee_name="Admin")
        db = MagicMock()
        # Each request first validates active DB user, then worker/site
        db.query.return_value.filter.return_value.first.side_effect = [admin_user, worker, site, admin_user, worker, site]

        client = self._build_client(db)
        token = self.create_token({"sub": str(admin_user.id), "role": "admin", "site_id": str(site.id), "selected_site_id": str(site.id)})
        headers = {"Authorization": f"Bearer {token}"}
        png_bytes = _make_image_bytes("PNG")
        jpeg_bytes = _make_image_bytes("JPEG")
        embedding_json = json.dumps([0.1] * 192)

        with (
            patch.object(self.workers, "upload_file_to_r2") as mock_w_r2,
            patch.object(self.mobile, "upload_file_to_r2") as mock_m_r2,
            patch.object(self.mobile, "log_action"),
        ):
            r_asset = client.post(
                "/workers/W-1/assets",
                headers=headers,
                files={"file": ("../../my photo.png", png_bytes, "application/octet-stream")},
            )
            r_enroll = client.post(
                "/mobile/enroll-face/W-1",
                headers=headers,
                data={"embedding": embedding_json},
                files={"photo": ("selfie.jpg", jpeg_bytes, "image/jpeg")},
            )

        self.assertEqual(r_asset.status_code, 200, r_asset.text)
        body = r_asset.json()
        self.assertNotIn("..", body["key"])
        self.assertTrue(body["key"].startswith("Site_Alpha/W-1/Assets/"))
        self.assertTrue(body["name"].endswith(".png"))
        self.assertEqual(body["content_type"], "image/png")
        mock_w_r2.assert_called_once()

        self.assertEqual(r_enroll.status_code, 200, r_enroll.text)
        mock_m_r2.assert_called_once()

    def test_valid_webp_upload_succeeds(self):
        site = SimpleNamespace(id=uuid.uuid4(), name="Site Alpha", timezone="UTC")
        worker = SimpleNamespace(id="W-1", full_name="Worker One", site_id=site.id)
        admin_user = SimpleNamespace(id=uuid.uuid4(), role="admin", status="active", site_id=None, employee_name="Admin")
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [admin_user, worker, site]
        client = self._build_client(db)
        token = self.create_token({"sub": str(admin_user.id), "role": "admin"})
        headers = {"Authorization": f"Bearer {token}"}
        webp_bytes = _make_image_bytes("WEBP")

        with patch.object(self.workers, "upload_file_to_r2") as mock_w_r2:
            res = client.post(
                "/workers/W-1/assets",
                headers=headers,
                files={"file": ("photo.webp", webp_bytes, "image/webp")},
            )

        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["content_type"], "image/webp")
        self.assertTrue(res.json()["name"].endswith(".webp"))
        mock_w_r2.assert_called_once()

    def test_image_dimension_pixel_bomb_truncated_and_mime_mismatch_rejected(self):
        worker = SimpleNamespace(id="W-1", full_name="Worker One", site_id=uuid.uuid4())
        admin_user = SimpleNamespace(id=uuid.uuid4(), role="admin", status="active", site_id=None, employee_name="Admin")
        token = self.create_token({"sub": str(admin_user.id), "role": "admin"})
        headers = {"Authorization": f"Bearer {token}"}
        jpeg_bytes = _make_image_bytes("JPEG")
        png_bytes = _make_image_bytes("PNG")
        truncated_jpeg = jpeg_bytes[: max(4, len(jpeg_bytes) // 2)]

        # 1. Exceeds max width/height
        db1 = MagicMock()
        db1.query.return_value.filter.return_value.first.side_effect = [admin_user, worker]
        with (
            patch.dict("os.environ", {"MAX_IMAGE_WIDTH": "16", "MAX_IMAGE_HEIGHT": "16"}),
            patch.object(self.workers, "upload_file_to_r2") as mock_r2,
        ):
            r_dim = self._build_client(db1).post(
                "/workers/W-1/assets",
                headers=headers,
                files={"file": ("big.jpg", jpeg_bytes, "image/jpeg")},
            )
        self.assertEqual(r_dim.status_code, 413)
        mock_r2.assert_not_called()

        # 2. Exceeds max pixel count
        db2 = MagicMock()
        db2.query.return_value.filter.return_value.first.side_effect = [admin_user, worker]
        with (
            patch.dict("os.environ", {"MAX_IMAGE_PIXELS": "500"}),
            patch.object(self.workers, "upload_file_to_r2") as mock_r2,
        ):
            r_px = self._build_client(db2).post(
                "/workers/W-1/assets",
                headers=headers,
                files={"file": ("px.jpg", jpeg_bytes, "image/jpeg")},
            )
        self.assertEqual(r_px.status_code, 413)
        mock_r2.assert_not_called()

        # 3. Decompression bomb error/warning handled cleanly as 413
        db3 = MagicMock()
        db3.query.return_value.filter.return_value.first.side_effect = [admin_user, worker]
        with (
            patch("app.services.upload_validation.Image.open", side_effect=Image.DecompressionBombError("bomb")),
            patch.object(self.workers, "upload_file_to_r2") as mock_r2,
        ):
            r_bomb = self._build_client(db3).post(
                "/workers/W-1/assets",
                headers=headers,
                files={"file": ("bomb.jpg", jpeg_bytes, "image/jpeg")},
            )
        self.assertEqual(r_bomb.status_code, 413)
        mock_r2.assert_not_called()

        # 4. Truncated JPEG fails full decode (img.load()) -> 400
        db4 = MagicMock()
        db4.query.return_value.filter.return_value.first.side_effect = [admin_user, worker]
        with patch.object(self.workers, "upload_file_to_r2") as mock_r2:
            r_trunc = self._build_client(db4).post(
                "/workers/W-1/assets",
                headers=headers,
                files={"file": ("trunc.jpg", truncated_jpeg, "image/jpeg")},
            )
        self.assertEqual(r_trunc.status_code, 400)
        mock_r2.assert_not_called()

        # 5. Declared MIME type mismatch (PNG bytes declared as image/jpeg) -> 415
        db5 = MagicMock()
        db5.query.return_value.filter.return_value.first.side_effect = [admin_user, worker]
        with patch.object(self.workers, "upload_file_to_r2") as mock_r2:
            r_mime = self._build_client(db5).post(
                "/workers/W-1/assets",
                headers=headers,
                files={"file": ("spoof.jpg", png_bytes, "image/jpeg")},
            )
        self.assertEqual(r_mime.status_code, 415)
        mock_r2.assert_not_called()

    def test_upload_size_configuration_and_upper_bound(self):
        from app.services.upload_validation import (
            DEFAULT_MAX_UPLOAD_BYTES,
            HARD_MAX_UPLOAD_BYTES,
            get_max_upload_bytes,
        )

        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(get_max_upload_bytes(), DEFAULT_MAX_UPLOAD_BYTES)

        with patch.dict("os.environ", {"MAX_UPLOAD_BYTES": "2048"}, clear=True):
            self.assertEqual(get_max_upload_bytes(), 2048)

        with patch.dict("os.environ", {"MAX_UPLOAD_SIZE_MB": "5"}, clear=True):
            self.assertEqual(get_max_upload_bytes(), 5 * 1024 * 1024)

        for bad in ("0", "-10", "not-a-number"):
            with patch.dict("os.environ", {"MAX_UPLOAD_BYTES": bad, "MAX_UPLOAD_SIZE_MB": bad}, clear=True):
                self.assertEqual(get_max_upload_bytes(), DEFAULT_MAX_UPLOAD_BYTES)

        with patch.dict("os.environ", {"MAX_UPLOAD_SIZE_MB": "500"}, clear=True):
            self.assertEqual(get_max_upload_bytes(), HARD_MAX_UPLOAD_BYTES)

        with patch.dict("os.environ", {"MAX_UPLOAD_BYTES": str(1024 * 1024 * 1024)}, clear=True):
            self.assertEqual(get_max_upload_bytes(), HARD_MAX_UPLOAD_BYTES)
