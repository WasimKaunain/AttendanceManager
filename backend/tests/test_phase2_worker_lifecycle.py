import sys
import unittest
import uuid
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _import_mobile():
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


class TestPhase2WorkerLifecycle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mobile = _import_mobile()

    def _client(self, db, site_id: uuid.UUID):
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

    def test_inactive_and_deleted_worker_check_in_rejected_with_403(self):
        site = _make_site()
        for label, status, is_deleted in [
            ("inactive", "inactive", False),
            ("deleted", "active", True),
        ]:
            worker = SimpleNamespace(
                id="EMP-X",
                full_name=f"Worker {label}",
                status=status,
                is_deleted=is_deleted,
                daily_working_hours=8.0,
            )
            db = MagicMock()
            # Site, Worker, device_attendance_id lookup (None)
            db.query.return_value.filter.return_value.first.side_effect = [site, worker, None]
            client = self._client(db, site.id)

            res = client.post(
                "/mobile/offline/check-in",
                data={
                    "worker_id": worker.id,
                    "latitude": "24.7136",
                    "longitude": "46.6753",
                    "device_time_utc": "2026-12-12T08:00:00Z",
                    "local_verified": "true",
                    "similarity_score": "0.88",
                    "threshold": "0.78",
                    "device_attendance_id": f"dev-{label}-in",
                },
            )

            self.assertEqual(res.status_code, 403, res.text)
            db.add.assert_not_called()
            db.commit.assert_not_called()

    def test_inactive_and_deleted_worker_check_out_rejected_with_403(self):
        site = _make_site()
        for label, status, is_deleted in [
            ("inactive", "inactive", False),
            ("deleted", "active", True),
        ]:
            worker = SimpleNamespace(
                id="EMP-X",
                full_name=f"Worker {label}",
                status=status,
                is_deleted=is_deleted,
                daily_working_hours=8.0,
            )
            db = MagicMock()
            db.query.return_value.filter.return_value.first.side_effect = [site, worker, None]
            client = self._client(db, site.id)

            res = client.post(
                "/mobile/offline/check-out",
                data={
                    "worker_id": worker.id,
                    "latitude": "24.7136",
                    "longitude": "46.6753",
                    "device_time_utc": "2026-12-12T15:00:00Z",
                    "local_verified": "true",
                    "similarity_score": "0.88",
                    "threshold": "0.78",
                    "device_attendance_id": f"dev-{label}-out",
                },
            )

            self.assertEqual(res.status_code, 403, res.text)
            db.commit.assert_not_called()

    def test_failed_attempt_for_inactive_worker_remains_failed_attempt_recorded(self):
        site = _make_site()
        inactive_worker = SimpleNamespace(
            id="EMP-INACTIVE",
            full_name="Inactive Worker",
            status="inactive",
            is_deleted=False,
            daily_working_hours=8.0,
        )
        db = MagicMock()
        # Site, Worker, existing FaceLog (None)
        db.query.return_value.filter.return_value.first.side_effect = [site, inactive_worker, None]
        client = self._client(db, site.id)

        with patch.object(self.mobile, "log_face", return_value="face-inactive-1") as mock_log_face:
            res = client.post(
                "/mobile/offline/check-in",
                data={
                    "worker_id": inactive_worker.id,
                    "latitude": "24.7136",
                    "longitude": "46.6753",
                    "device_time_utc": "2026-12-12T08:00:00Z",
                    "local_verified": "false",
                    "similarity_score": "0.52",
                    "threshold": "0.78",
                    "device_attendance_id": "dev-inactive-fail-1",
                },
            )

        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertTrue(body["persisted"])
        self.assertEqual(body["outcome"], "failed_attempt_recorded")
        self.assertFalse(body["local_verified"])
        mock_log_face.assert_called_once()
        db.add.assert_not_called()

    def test_persisted_event_retry_after_worker_deleted_returns_idempotent_ack(self):
        site = _make_site()
        deleted_worker = SimpleNamespace(
            id="EMP-DEL",
            full_name="Deleted Worker",
            status="inactive",
            is_deleted=True,
            daily_working_hours=8.0,
        )
        existing_record = SimpleNamespace(
            id=uuid.uuid4(),
            worker_id=deleted_worker.id,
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
            device_attendance_id="dev-persisted-before-delete",
        )
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [site, deleted_worker, existing_record]
        client = self._client(db, site.id)

        res = client.post(
            "/mobile/offline/check-in",
            data={
                "worker_id": deleted_worker.id,
                "latitude": "24.7136",
                "longitude": "46.6753",
                "device_time_utc": "2026-12-12T08:00:00Z",
                "local_verified": "true",
                "similarity_score": "0.90",
                "threshold": "0.78",
                "device_attendance_id": "dev-persisted-before-delete",
            },
        )

        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertTrue(body["persisted"])
        self.assertEqual(body["outcome"], "attendance_recorded")
        self.assertEqual(body["event_id"], str(existing_record.id))
        db.add.assert_not_called()

    def test_sync_workers_returns_active_worker_ids(self):
        w1 = SimpleNamespace(
            id="W1",
            full_name="Active One",
            mobile="111",
            status="active",
            updated_at=datetime(2026, 12, 12, 8, 0, 0),
            face_embedding=[0.1] * 192,
        )
        db = MagicMock()
        db.query.return_value.filter.return_value.order_by.return_value.all.return_value = [w1]
        db.query.return_value.filter.return_value.all.return_value = [("W1",)]

        res = self.mobile.mobile_sync_workers(
            updated_after=None,
            include_embeddings=True,
            user={"sub": str(uuid.uuid4()), "role": "admin", "site_id": str(uuid.uuid4())},
            db=db,
        )

        self.assertEqual(res["count"], 1)
        self.assertEqual(res["active_worker_ids"], ["W1"])
