import io
import sys
import unittest
import uuid
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import HTTPException, UploadFile

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _import_mobile_module():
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

        return mobile


def _make_upload(filename: str = "selfie.jpg", content: bytes | None = None) -> UploadFile:
    if content is None:
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (16, 16), color=(100, 150, 200)).save(buf, format="JPEG")
        content = buf.getvalue()
    return UploadFile(filename=filename, file=io.BytesIO(content))


def _make_site():
    return SimpleNamespace(
        id=uuid.uuid4(),
        name="Site Alpha",
        project_id=uuid.uuid4(),
        latitude=24.7136,
        longitude=46.6753,
        geofence_radius=200.0,
        boundary_type="circle",
        polygon_coords=None,
        timezone="UTC",
    )


def _make_worker():
    return SimpleNamespace(
        id="EMP-001",
        full_name="Test Worker",
        face_embedding=[0.1, 0.2, 0.3],
        daily_working_hours=8.0,
    )


class TestPhase2CSync(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mobile = _import_mobile_module()

    def _user(self, site_id: uuid.UUID):
        return {
            "sub": str(uuid.uuid4()),
            "role": "site_incharge",
            "name": "Incharge",
            "selected_site_id": str(site_id),
        }

    def test_failed_attempt_persisted_and_acked_with_200_shape(self):
        site = _make_site()
        worker = _make_worker()
        db = MagicMock()
        # Query sequence: Site, Worker, existing FaceLog by device_attendance_id
        db.query.return_value.filter.return_value.first.side_effect = [site, worker, None]

        with (
            patch.object(self.mobile, "is_within_geofence", return_value=(True, 10.0, 0)),
            patch.object(self.mobile, "save_compressed_failed_face_image", return_value="failed/selfie.jpg") as mock_save,
            patch.object(self.mobile, "log_face", return_value="face-log-123") as mock_log_face,
            patch.object(self.mobile, "log_geofence") as mock_log_geo,
        ):
            res = self.mobile.offline_check_in(
                worker_id=worker.id,
                latitude=24.7136,
                longitude=46.6753,
                device_time_utc="2026-12-10T08:00:00Z",
                local_verified=False,
                similarity_score=0.41,
                threshold=0.75,
                device_attendance_id="dev-fail-1",
                photo=_make_upload(),
                user=self._user(site.id),
                db=db,
            )

        self.assertTrue(res["persisted"])
        self.assertEqual(res["outcome"], "failed_attempt_recorded")
        self.assertEqual(res["event_id"], "face-log-123")
        self.assertEqual(res["device_attendance_id"], "dev-fail-1")
        self.assertTrue(res["photo_stored"])
        self.assertFalse(res["local_verified"])
        mock_save.assert_called_once()
        mock_log_face.assert_called_once()
        self.assertEqual(mock_log_face.call_args.kwargs.get("device_attendance_id"), "dev-fail-1")
        self.assertTrue(mock_log_face.call_args.kwargs.get("raise_on_error"))
        mock_log_geo.assert_not_called()

    def test_repeated_failed_attempt_is_idempotent_without_duplicate_r2_or_log_face(self):
        site = _make_site()
        worker = _make_worker()
        existing_face_log = SimpleNamespace(
            id=uuid.uuid4(),
            device_attendance_id="dev-fail-dup",
            selfie_object_key="failed/existing-fail.jpg",
        )
        db = MagicMock()
        # Query sequence: Site, Worker, existing FaceLog by device_attendance_id
        db.query.return_value.filter.return_value.first.side_effect = [
            site,
            worker,
            existing_face_log,
        ]

        with (
            patch.object(self.mobile, "is_within_geofence", return_value=(True, 10.0, 0)),
            patch.object(self.mobile, "upload_file_to_r2") as mock_r2,
            patch.object(self.mobile, "log_face") as mock_log_face,
            patch.object(self.mobile, "log_geofence") as mock_log_geo,
        ):
            res = self.mobile.offline_check_in(
                worker_id=worker.id,
                latitude=24.7136,
                longitude=46.6753,
                device_time_utc="2026-12-10T08:00:00Z",
                local_verified=False,
                similarity_score=0.41,
                threshold=0.75,
                device_attendance_id="dev-fail-dup",
                photo=_make_upload(),
                user=self._user(site.id),
                db=db,
            )

        self.assertTrue(res["persisted"])
        self.assertEqual(res["outcome"], "failed_attempt_recorded")
        self.assertEqual(res["event_id"], str(existing_face_log.id))
        self.assertTrue(res["photo_stored"])
        mock_r2.assert_not_called()
        mock_log_face.assert_not_called()
        mock_log_geo.assert_not_called()

    def test_failed_attempt_r2_upload_failure_returns_500_before_log_face(self):
        site = _make_site()
        worker = _make_worker()
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        with (
            patch.object(self.mobile, "save_compressed_failed_face_image", side_effect=RuntimeError("R2 down")),
            patch.object(self.mobile, "log_face") as mock_log_face,
        ):
            with self.assertRaises(HTTPException) as ctx:
                self.mobile._handle_offline_failed_attempt(
                    db=db,
                    event_type="offline_check_in",
                    worker=worker,
                    site=site,
                    similarity_score=0.4,
                    threshold=0.75,
                    device_attendance_id="dev-r2-err",
                    photo=_make_upload(),
                    notes="Local face verification failed",
                )

        self.assertEqual(ctx.exception.status_code, 500)
        mock_log_face.assert_not_called()

    def test_failed_attempt_db_persistence_failure_returns_500(self):
        site = _make_site()
        worker = _make_worker()
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        with (
            patch.object(self.mobile, "save_compressed_failed_face_image", return_value="failed/fail.jpg"),
            patch.object(self.mobile, "log_face", side_effect=RuntimeError("DB write failed")),
        ):
            with self.assertRaises(HTTPException) as ctx:
                self.mobile._handle_offline_failed_attempt(
                    db=db,
                    event_type="offline_check_in",
                    worker=worker,
                    site=site,
                    similarity_score=0.4,
                    threshold=0.75,
                    device_attendance_id="dev-db-err",
                    photo=_make_upload(),
                    notes="Local face verification failed",
                )

        self.assertEqual(ctx.exception.status_code, 500)

    def test_repeated_offline_check_in_does_not_duplicate_geofence_face_or_audit_logs(self):
        site = _make_site()
        worker = _make_worker()
        existing_record = SimpleNamespace(
            id=uuid.uuid4(),
            worker_id=worker.id,
            site_id=site.id,
            project_id=site.project_id,
            check_in_site_id=site.id,
            check_out_site_id=None,
            geofence_valid=True,
            is_late=False,
            late_minutes=0,
            date=date(2026, 12, 10),
            check_in_time=datetime(2026, 12, 10, 8, 0, 0),
            check_out_time=None,
            total_hours=None,
            overtime_hours=None,
            status="checked_in",
            check_in_lat=24.7136,
            check_in_lng=46.6753,
            check_in_selfie_url="https://r2.example/in.jpg",
            check_out_selfie_url=None,
            verification_method="offline_face",
            device_attendance_id="dev-in-dup",
            check_out_device_attendance_id=None,
        )
        db = MagicMock()
        # Query sequence: Site, Worker, existing AttendanceRecord by device_attendance_id
        db.query.return_value.filter.return_value.first.side_effect = [
            site,
            worker,
            existing_record,
        ]

        with (
            patch.object(self.mobile, "is_within_geofence", return_value=(True, 10.0, 0)),
            patch.object(self.mobile, "log_geofence") as mock_log_geo,
            patch.object(self.mobile, "log_face") as mock_log_face,
            patch.object(self.mobile, "log_action") as mock_log_action,
            patch.object(self.mobile, "upload_file_to_r2") as mock_r2,
        ):
            res = self.mobile.offline_check_in(
                worker_id=worker.id,
                latitude=24.7136,
                longitude=46.6753,
                device_time_utc="2026-12-10T08:00:00Z",
                local_verified=True,
                similarity_score=0.92,
                threshold=0.75,
                device_attendance_id="dev-in-dup",
                photo=_make_upload(),
                user=self._user(site.id),
                db=db,
            )

        self.assertTrue(res["persisted"])
        self.assertEqual(res["outcome"], "attendance_recorded")
        self.assertEqual(res["event_id"], str(existing_record.id))
        mock_log_geo.assert_not_called()
        mock_log_face.assert_not_called()
        mock_log_action.assert_not_called()
        mock_r2.assert_not_called()
        db.add.assert_not_called()

    def test_repeated_offline_check_out_with_same_device_attendance_id_is_idempotent(self):
        site = _make_site()
        worker = _make_worker()
        existing_checkout = SimpleNamespace(
            id=uuid.uuid4(),
            worker_id=worker.id,
            site_id=site.id,
            project_id=site.project_id,
            check_in_site_id=site.id,
            check_out_site_id=site.id,
            geofence_valid=True,
            is_late=False,
            late_minutes=0,
            date=date(2026, 12, 10),
            check_in_time=datetime(2026, 12, 10, 8, 0, 0),
            check_out_time=datetime(2026, 12, 10, 17, 0, 0),
            total_hours=9.0,
            overtime_hours=1.0,
            status="checked_out",
            check_in_lat=24.7136,
            check_in_lng=46.6753,
            check_in_selfie_url=None,
            check_out_selfie_url="https://r2.example/out.jpg",
            verification_method="offline_face",
            device_attendance_id="dev-in-1",
            check_out_device_attendance_id="dev-out-dup",
        )
        db = MagicMock()
        # Query sequence: Site, Worker, existing AttendanceRecord by check_out_device_attendance_id
        db.query.return_value.filter.return_value.first.side_effect = [
            site,
            worker,
            existing_checkout,
        ]

        with (
            patch.object(self.mobile, "is_within_geofence", return_value=(True, 10.0, 0)),
            patch.object(self.mobile, "log_geofence") as mock_log_geo,
            patch.object(self.mobile, "log_face") as mock_log_face,
            patch.object(self.mobile, "log_action") as mock_log_action,
            patch.object(self.mobile, "upload_file_to_r2") as mock_r2,
        ):
            res = self.mobile.offline_check_out(
                worker_id=worker.id,
                latitude=24.7136,
                longitude=46.6753,
                device_time_utc="2026-12-10T17:00:00Z",
                local_verified=True,
                similarity_score=0.91,
                threshold=0.75,
                device_attendance_id="dev-out-dup",
                photo=_make_upload(),
                user=self._user(site.id),
                db=db,
            )

        self.assertTrue(res["persisted"])
        self.assertEqual(res["outcome"], "attendance_recorded")
        self.assertEqual(res["event_id"], str(existing_checkout.id))
        self.assertEqual(res["status"], "checked_out")
        self.assertTrue(res["photo_stored"])
        mock_log_geo.assert_not_called()
        mock_log_face.assert_not_called()
        mock_log_action.assert_not_called()
        mock_r2.assert_not_called()
        db.commit.assert_not_called()

    def test_duplicate_offline_check_out_with_different_device_attendance_id_returns_400(self):
        site = _make_site()
        worker = _make_worker()
        already_checked_out = SimpleNamespace(
            id=uuid.uuid4(),
            worker_id=worker.id,
            site_id=site.id,
            project_id=site.project_id,
            date=date(2026, 12, 10),
            check_in_time=datetime(2026, 12, 10, 8, 0, 0),
            check_out_time=datetime(2026, 12, 10, 17, 0, 0),
            status="checked_out",
            check_out_device_attendance_id="dev-out-original",
        )
        db = MagicMock()
        # Query sequence: Site, Worker, check_out_device_attendance_id lookup (None), today's record
        db.query.return_value.filter.return_value.first.side_effect = [
            site,
            worker,
            None,
            already_checked_out,
        ]

        with (
            patch.object(self.mobile, "is_within_geofence", return_value=(True, 10.0, 0)),
            patch.object(self.mobile, "log_geofence"),
        ):
            with self.assertRaises(HTTPException) as ctx:
                self.mobile.offline_check_out(
                    worker_id=worker.id,
                    latitude=24.7136,
                    longitude=46.6753,
                    device_time_utc="2026-12-10T17:05:00Z",
                    local_verified=True,
                    similarity_score=0.91,
                    threshold=0.75,
                    device_attendance_id="dev-out-different",
                    photo=None,
                    user=self._user(site.id),
                    db=db,
                )

        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(ctx.exception.detail, "Already checked out")

    def test_partial_persistence_r2_failure_then_retry_completes_safely(self):
        site = _make_site()
        worker = _make_worker()
        db1 = MagicMock()
        # Site, Worker, device_attendance_id lookup (None), today's record lookup (None)
        db1.query.return_value.filter.return_value.first.side_effect = [site, worker, None, None]

        with (
            patch.object(self.mobile, "is_within_geofence", return_value=(True, 10.0, 0)),
            patch.object(self.mobile, "log_geofence", return_value="geo-1"),
            patch.object(self.mobile, "log_face", return_value="face-1"),
            patch.object(self.mobile, "save_compressed_attendance_image", side_effect=RuntimeError("R2 timeout")),
        ):
            with self.assertRaises(HTTPException) as ctx:
                self.mobile.offline_check_in(
                    worker_id=worker.id,
                    latitude=24.7136,
                    longitude=46.6753,
                    device_time_utc="2026-12-10T08:00:00Z",
                    local_verified=True,
                    similarity_score=0.92,
                    threshold=0.75,
                    device_attendance_id="dev-partial-1",
                    photo=_make_upload(),
                    user=self._user(site.id),
                    db=db1,
                )

        self.assertEqual(ctx.exception.status_code, 500)
        db1.commit.assert_not_called()

        # Retry after R2 recovers: completes safely without duplicating attendance
        db2 = MagicMock()
        db2.query.return_value.filter.return_value.first.side_effect = [site, worker, None, None]
        with (
            patch.object(self.mobile, "is_within_geofence", return_value=(True, 10.0, 0)),
            patch.object(self.mobile, "log_geofence", return_value="geo-1"),
            patch.object(self.mobile, "log_face", return_value="face-1"),
            patch.object(self.mobile, "save_compressed_attendance_image", return_value="att/in.jpg"),
            patch.object(self.mobile, "log_action"),
        ):
            res = self.mobile.offline_check_in(
                worker_id=worker.id,
                latitude=24.7136,
                longitude=46.6753,
                device_time_utc="2026-12-10T08:00:00Z",
                local_verified=True,
                similarity_score=0.92,
                threshold=0.75,
                device_attendance_id="dev-partial-1",
                photo=_make_upload(),
                user=self._user(site.id),
                db=db2,
            )

        self.assertTrue(res["persisted"])
        self.assertEqual(res["outcome"], "attendance_recorded")
        self.assertTrue(res["photo_stored"])
        db2.commit.assert_called_once()

    def test_concurrent_check_in_integrity_error_returns_idempotent_record(self):
        from sqlalchemy.exc import IntegrityError

        site = _make_site()
        worker = _make_worker()
        existing_record = SimpleNamespace(
            id=uuid.uuid4(),
            worker_id=worker.id,
            site_id=site.id,
            project_id=site.project_id,
            check_in_site_id=site.id,
            check_out_site_id=None,
            geofence_valid=True,
            is_late=False,
            late_minutes=0,
            date=date(2026, 12, 10),
            check_in_time=datetime(2026, 12, 10, 8, 0, 0),
            check_out_time=None,
            total_hours=None,
            overtime_hours=None,
            status="checked_in",
            check_in_lat=24.7136,
            check_in_lng=46.6753,
            check_in_selfie_url=None,
            check_out_selfie_url=None,
            verification_method="offline_face",
            device_attendance_id="dev-race-1",
            check_out_device_attendance_id=None,
        )
        db = MagicMock()
        # Site, Worker, device_attendance_id (None), today's record (None), post-IntegrityError re-query
        db.query.return_value.filter.return_value.first.side_effect = [
            site,
            worker,
            None,
            None,
            existing_record,
        ]
        db.commit.side_effect = IntegrityError("dup", {}, Exception("unique violation"))

        with (
            patch.object(self.mobile, "is_within_geofence", return_value=(True, 10.0, 0)),
            patch.object(self.mobile, "log_geofence"),
            patch.object(self.mobile, "log_face"),
        ):
            res = self.mobile.offline_check_in(
                worker_id=worker.id,
                latitude=24.7136,
                longitude=46.6753,
                device_time_utc="2026-12-10T08:00:00Z",
                local_verified=True,
                similarity_score=0.92,
                threshold=0.75,
                device_attendance_id="dev-race-1",
                photo=None,
                user=self._user(site.id),
                db=db,
            )

        db.rollback.assert_called_once()
        self.assertTrue(res["persisted"])
        self.assertEqual(res["event_id"], str(existing_record.id))


class TestPhase2CHttpResponseSerialization(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mobile = _import_mobile_module()

    def _make_client(self, db, site_id: uuid.UUID):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        app = FastAPI()
        app.include_router(self.mobile.router)
        app.dependency_overrides[self.mobile.require_mobile_user] = lambda: {
            "sub": str(uuid.uuid4()),
            "role": "site_incharge",
            "name": "Incharge",
            "selected_site_id": str(site_id),
        }
        app.dependency_overrides[self.mobile.get_db] = lambda: db
        return TestClient(app)

    def test_http_offline_check_in_with_real_date_and_idempotent_retry(self):
        site = _make_site()
        worker = _make_worker()
        stored_id = uuid.uuid4()

        def fake_refresh(obj):
            if getattr(obj, "id", None) is None:
                obj.id = stored_id

        db = MagicMock()
        db.refresh.side_effect = fake_refresh
        # Initial call: Site, Worker, device_attendance_id (None), today's record (None)
        db.query.return_value.filter.return_value.first.side_effect = [site, worker, None, None]

        client = self._make_client(db, site.id)
        payload = {
            "worker_id": worker.id,
            "latitude": "24.7136",
            "longitude": "46.6753",
            "device_time_utc": "2026-12-12T08:00:00Z",
            "local_verified": "true",
            "similarity_score": "0.92",
            "threshold": "0.75",
            "device_attendance_id": "dev-http-in-1",
        }

        with (
            patch.object(self.mobile, "is_within_geofence", return_value=(True, 10.0, 0)),
            patch.object(self.mobile, "log_geofence") as mock_geo,
            patch.object(self.mobile, "log_face") as mock_face,
            patch.object(self.mobile, "log_action") as mock_action,
        ):
            r1 = client.post("/mobile/offline/check-in", data=payload)

        self.assertEqual(r1.status_code, 200, r1.text)
        body1 = r1.json()
        self.assertTrue(body1["persisted"])
        self.assertEqual(body1["outcome"], "attendance_recorded")
        self.assertEqual(body1["device_attendance_id"], "dev-http-in-1")
        self.assertEqual(body1["date"], "2026-12-12")
        self.assertEqual(body1["event_id"], str(stored_id))
        mock_geo.assert_called_once()
        mock_face.assert_called_once()
        mock_action.assert_called_once()

        # Retry with same device_attendance_id
        existing = SimpleNamespace(
            id=stored_id,
            worker_id=worker.id,
            check_in_site_id=site.id,
            check_out_site_id=None,
            project_id=site.project_id,
            date=date(2026, 12, 12),
            check_in_time=datetime(2026, 12, 12, 8, 0, 0),
            check_out_time=None,
            status="checked_in",
            total_hours=None,
            overtime_hours=None,
            is_late=False,
            check_in_selfie_url=None,
            device_attendance_id="dev-http-in-1",
        )
        db2 = MagicMock()
        db2.query.return_value.filter.return_value.first.side_effect = [site, worker, existing]
        client2 = self._make_client(db2, site.id)

        with (
            patch.object(self.mobile, "is_within_geofence", return_value=(True, 10.0, 0)),
            patch.object(self.mobile, "log_geofence") as mock_geo2,
            patch.object(self.mobile, "log_face") as mock_face2,
            patch.object(self.mobile, "log_action") as mock_action2,
        ):
            r2 = client2.post("/mobile/offline/check-in", data=payload)

        self.assertEqual(r2.status_code, 200, r2.text)
        body2 = r2.json()
        self.assertTrue(body2["persisted"])
        self.assertEqual(body2["outcome"], "attendance_recorded")
        self.assertEqual(body2["device_attendance_id"], "dev-http-in-1")
        self.assertEqual(body2["date"], "2026-12-12")
        self.assertEqual(body2["event_id"], str(stored_id))
        mock_geo2.assert_not_called()
        mock_face2.assert_not_called()
        mock_action2.assert_not_called()
        db2.add.assert_not_called()

    def test_http_offline_check_in_failed_attempt_serializes_with_none_date(self):
        site = _make_site()
        worker = _make_worker()
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [site, worker, None]
        client = self._make_client(db, site.id)

        with patch.object(self.mobile, "log_face", return_value="face-http-1"):
            res = client.post(
                "/mobile/offline/check-in",
                data={
                    "worker_id": worker.id,
                    "latitude": "24.7136",
                    "longitude": "46.6753",
                    "device_time_utc": "2026-12-12T08:00:00Z",
                    "local_verified": "false",
                    "similarity_score": "0.42",
                    "threshold": "0.75",
                    "device_attendance_id": "dev-http-fail-1",
                },
            )

        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertTrue(body["persisted"])
        self.assertEqual(body["outcome"], "failed_attempt_recorded")
        self.assertEqual(body["device_attendance_id"], "dev-http-fail-1")
        self.assertFalse(body["local_verified"])
        self.assertIsNone(body["date"])

    def test_http_offline_check_out_with_real_date_serializes_cleanly(self):
        site = _make_site()
        worker = _make_worker()
        record_id = uuid.uuid4()
        existing = SimpleNamespace(
            id=record_id,
            worker_id=worker.id,
            check_in_site_id=site.id,
            check_out_site_id=None,
            project_id=site.project_id,
            date=date(2026, 12, 12),
            check_in_time=datetime(2026, 12, 12, 6, 0, 0),
            check_out_time=None,
            status="checked_in",
            total_hours=None,
            overtime_hours=None,
            is_late=False,
            check_in_selfie_url=None,
            check_out_selfie_url=None,
            geofence_valid=True,
            device_attendance_id="dev-http-in-1",
            check_out_device_attendance_id=None,
        )
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [site, worker, None, existing]
        client = self._make_client(db, site.id)

        with (
            patch.object(self.mobile, "is_within_geofence", return_value=(True, 10.0, 0)),
            patch.object(self.mobile, "log_geofence"),
            patch.object(self.mobile, "log_face"),
            patch.object(self.mobile, "log_action"),
        ):
            res = client.post(
                "/mobile/offline/check-out",
                data={
                    "worker_id": worker.id,
                    "latitude": "24.7136",
                    "longitude": "46.6753",
                    "device_time_utc": "2026-12-12T16:00:00Z",
                    "local_verified": "true",
                    "similarity_score": "0.93",
                    "threshold": "0.75",
                    "device_attendance_id": "dev-http-out-1",
                },
            )

        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertTrue(body["persisted"])
        self.assertEqual(body["outcome"], "attendance_recorded")
        self.assertEqual(body["device_attendance_id"], "dev-http-out-1")
        self.assertEqual(body["date"], "2026-12-12")
        self.assertEqual(body["status"], "checked_out")
