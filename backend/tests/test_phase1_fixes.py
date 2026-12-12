import importlib
import io
import os
import sys
import unittest
import uuid
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import HTTPException, UploadFile
from jose import jwt

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


class TestSecurityConfig(unittest.TestCase):
    def _reload_security_with_env(self, env_overrides: dict[str, str | None]):
        import app.core.security as security

        clean_env = {k: v for k, v in os.environ.items() if k != "SECRET_KEY"}
        for k, v in env_overrides.items():
            if v is None:
                clean_env.pop(k, None)
            else:
                clean_env[k] = v

        with patch.dict(os.environ, clean_env, clear=True), patch("dotenv.load_dotenv"):
            return importlib.reload(security)

    def test_missing_secret_key_fails_startup(self):
        with self.assertRaises(RuntimeError):
            self._reload_security_with_env({"SECRET_KEY": None})

    def test_empty_secret_key_fails_startup(self):
        with self.assertRaises(RuntimeError):
            self._reload_security_with_env({"SECRET_KEY": "   "})

    def test_default_placeholder_secret_key_fails_startup(self):
        with self.assertRaises(RuntimeError):
            self._reload_security_with_env({"SECRET_KEY": "CHANGE_THIS_LATER"})

    def test_valid_secret_key_preserves_hs256_jwt(self):
        security = self._reload_security_with_env({"SECRET_KEY": "unit-test-secret-value"})
        token = security.create_access_token({"sub": "user-1", "role": "admin"})
        decoded = jwt.decode(token, "unit-test-secret-value", algorithms=["HS256"])
        self.assertEqual(decoded["sub"], "user-1")
        self.assertEqual(decoded["role"], "admin")
        self.assertIn("exp", decoded)


class TestSqlEchoConfig(unittest.TestCase):
    def _reload_session_with_echo(self, sql_echo: str | None):
        env = {"DATABASE_URL": "postgresql://user:pass@localhost:5432/testdb"}
        if sql_echo is not None:
            env["SQL_ECHO"] = sql_echo

        mock_engine = MagicMock()
        with (
            patch.dict(os.environ, env, clear=True),
            patch("dotenv.load_dotenv"),
            patch("sqlalchemy.create_engine", return_value=mock_engine) as create_engine_mock,
        ):
            import app.db.session as db_session

            reloaded = importlib.reload(db_session)
            return reloaded, create_engine_mock

    def test_sql_echo_disabled_by_default(self):
        reloaded, create_engine_mock = self._reload_session_with_echo(None)
        self.assertFalse(reloaded.SQL_ECHO)
        create_engine_mock.assert_called_once_with(
            "postgresql://user:pass@localhost:5432/testdb", echo=False
        )

    def test_sql_echo_disabled_when_false(self):
        reloaded, create_engine_mock = self._reload_session_with_echo("false")
        self.assertFalse(reloaded.SQL_ECHO)
        create_engine_mock.assert_called_once_with(
            "postgresql://user:pass@localhost:5432/testdb", echo=False
        )

    def test_sql_echo_enabled_when_true(self):
        reloaded, create_engine_mock = self._reload_session_with_echo("true")
        self.assertTrue(reloaded.SQL_ECHO)
        create_engine_mock.assert_called_once_with(
            "postgresql://user:pass@localhost:5432/testdb", echo=True
        )


def _import_mobile_module():
    with (
        patch.dict(
            os.environ,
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


class TestMobilePhase1Fixes(unittest.TestCase):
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

    def test_offline_check_in_without_device_attendance_id(self):
        site = _make_site()
        worker = _make_worker()

        db = MagicMock()
        # Query sequence: Site, Worker, existing AttendanceRecord (same day)
        db.query.return_value.filter.return_value.first.side_effect = [site, worker, None]

        with (
            patch.object(self.mobile, "is_within_geofence", return_value=(True, 10.0, 0)),
            patch.object(self.mobile, "log_geofence"),
            patch.object(self.mobile, "log_face"),
            patch.object(self.mobile, "log_action"),
        ):
            record = self.mobile.offline_check_in(
                worker_id=worker.id,
                latitude=24.7136,
                longitude=46.6753,
                device_time_utc="2026-12-10T08:00:00Z",
                local_verified=True,
                similarity_score=0.9,
                threshold=0.75,
                device_attendance_id=None,
                photo=None,
                user=self._user(site.id),
                db=db,
            )

        self.assertEqual(record["worker_id"], worker.id)
        self.assertIsNone(record["device_attendance_id"])
        self.assertEqual(record["status"], "checked_in")
        self.assertTrue(record["persisted"])
        db.add.assert_called_once()
        db.commit.assert_called_once()

    def test_offline_check_in_with_existing_device_attendance_id_is_idempotent(self):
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
            date=datetime(2026, 12, 10).date(),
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
            is_late=False,
            late_minutes=0,
            device_attendance_id="dev-123",
            check_out_device_attendance_id=None,
        )

        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [
            site,
            worker,
            existing_record,
        ]

        with (
            patch.object(self.mobile, "is_within_geofence", return_value=(True, 10.0, 0)),
            patch.object(self.mobile, "log_geofence"),
        ):
            result = self.mobile.offline_check_in(
                worker_id=worker.id,
                latitude=24.7136,
                longitude=46.6753,
                device_time_utc="2026-12-10T08:00:00Z",
                local_verified=True,
                similarity_score=0.9,
                threshold=0.75,
                device_attendance_id="dev-123",
                photo=None,
                user=self._user(site.id),
                db=db,
            )

        self.assertTrue(result["persisted"])
        self.assertEqual(result["id"], existing_record.id)
        self.assertEqual(result["device_attendance_id"], "dev-123")
        db.add.assert_not_called()

    def test_offline_check_out_rejects_outside_geofence_and_logs(self):
        site = _make_site()
        worker = _make_worker()
        existing_record = SimpleNamespace(
            id=uuid.uuid4(),
            worker_id=worker.id,
            check_in_time=datetime(2026, 12, 10, 6, 0, 0),
            check_out_time=None,
            status="checked_in",
            geofence_valid=True,
        )

        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [
            site,
            worker,
            None,
            existing_record,
        ]

        with (
            patch.object(self.mobile, "is_within_geofence", return_value=(False, 550.0, 0)),
            patch.object(self.mobile, "log_geofence") as log_geofence_mock,
            patch.object(self.mobile, "log_face") as log_face_mock,
        ):
            with self.assertRaises(HTTPException) as ctx:
                self.mobile.offline_check_out(
                    worker_id=worker.id,
                    latitude=24.7500,
                    longitude=46.7000,
                    device_time_utc="2026-12-10T17:00:00Z",
                    local_verified=True,
                    similarity_score=0.88,
                    threshold=0.75,
                    device_attendance_id="dev-out-1",
                    photo=None,
                    user=self._user(site.id),
                    db=db,
                )

        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.detail, "Outside geofence")
        self.assertIsNone(existing_record.check_out_time)
        self.assertEqual(existing_record.status, "checked_in")
        db.commit.assert_not_called()
        log_face_mock.assert_not_called()
        log_geofence_mock.assert_called_once()
        self.assertFalse(log_geofence_mock.call_args.kwargs["result"])
        self.assertEqual(log_geofence_mock.call_args.kwargs["worker_lat"], 24.7500)
        self.assertEqual(log_geofence_mock.call_args.kwargs["worker_lng"], 46.7000)

    def test_offline_check_out_succeeds_inside_geofence(self):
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
            date=datetime(2026, 12, 10).date(),
            check_in_time=datetime(2026, 12, 10, 6, 0, 0),
            check_out_time=None,
            total_hours=None,
            overtime_hours=None,
            status="checked_in",
            check_in_lat=24.7136,
            check_in_lng=46.6753,
            check_in_selfie_url=None,
            check_out_selfie_url=None,
            verification_method="offline_face",
            is_late=False,
            late_minutes=0,
            device_attendance_id="dev-in-1",
            check_out_device_attendance_id=None,
        )

        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [
            site,
            worker,
            None,
            existing_record,
        ]

        with (
            patch.object(self.mobile, "is_within_geofence", return_value=(True, 15.0, 0)),
            patch.object(self.mobile, "log_geofence") as log_geofence_mock,
            patch.object(self.mobile, "log_face"),
            patch.object(self.mobile, "log_action"),
        ):
            result = self.mobile.offline_check_out(
                worker_id=worker.id,
                latitude=24.7136,
                longitude=46.6753,
                device_time_utc="2026-12-10T16:00:00Z",
                local_verified=True,
                similarity_score=0.91,
                threshold=0.75,
                device_attendance_id="dev-out-2",
                photo=None,
                user=self._user(site.id),
                db=db,
            )

        self.assertTrue(result["persisted"])
        self.assertEqual(result["status"], "checked_out")
        self.assertTrue(existing_record.geofence_valid)
        self.assertEqual(result["total_hours"], 10)
        self.assertEqual(result["overtime_hours"], 2.0)
        db.commit.assert_called_once()
        log_geofence_mock.assert_called_once()
        self.assertTrue(log_geofence_mock.call_args.kwargs["result"])

    def test_check_in_cleans_up_temp_file_on_invalid_embedding(self):
        site = _make_site()
        worker = _make_worker()
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [site, worker, None]

        fixed_uuid = uuid.UUID("11111111-1111-1111-1111-111111111111")
        expected_temp = f"/tmp/{fixed_uuid}.jpg"

        with patch.object(self.mobile.uuid, "uuid4", return_value=fixed_uuid):
            with self.assertRaises(HTTPException) as ctx:
                self.mobile.check_in(
                    worker_id=worker.id,
                    latitude=24.7136,
                    longitude=46.6753,
                    embedding="{not-valid-json",
                    photo=_make_upload(),
                    user=self._user(site.id),
                    db=db,
                )

        self.assertEqual(ctx.exception.status_code, 400)
        self.assertFalse(os.path.exists(expected_temp))

    def test_check_out_cleans_up_temp_file_on_invalid_embedding(self):
        site = _make_site()
        worker = _make_worker()
        existing_record = SimpleNamespace(
            id=uuid.uuid4(),
            worker_id=worker.id,
            check_in_time=datetime(2026, 12, 10, 6, 0, 0),
            check_out_time=None,
        )
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [
            site,
            worker,
            existing_record,
        ]

        fixed_uuid = uuid.UUID("22222222-2222-2222-2222-222222222222")
        expected_temp = f"/tmp/{fixed_uuid}.jpg"

        with patch.object(self.mobile.uuid, "uuid4", return_value=fixed_uuid):
            with self.assertRaises(HTTPException) as ctx:
                self.mobile.check_out(
                    worker_id=worker.id,
                    latitude=24.7136,
                    longitude=46.6753,
                    embedding="{not-valid-json",
                    photo=_make_upload(),
                    user=self._user(site.id),
                    db=db,
                )

        self.assertEqual(ctx.exception.status_code, 400)
        self.assertFalse(os.path.exists(expected_temp))

    def test_check_in_keeps_temp_until_image_saved_then_cleans_up(self):
        site = _make_site()
        worker = _make_worker()
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [site, worker, None]

        fixed_uuid = uuid.UUID("33333333-3333-3333-3333-333333333333")
        expected_temp = f"/tmp/{fixed_uuid}.jpg"
        seen_exists = []

        def fake_save_image(temp_path, **_kwargs):
            seen_exists.append(os.path.exists(temp_path))
            return "Site_Alpha/EMP-001/Attendance Images/Checkin/img.jpg"

        with (
            patch.object(self.mobile.uuid, "uuid4", return_value=fixed_uuid),
            patch.object(self.mobile, "is_same_person", return_value=True),
            patch.object(self.mobile, "cosine_similarity", return_value=0.95),
            patch.object(self.mobile, "is_within_geofence", return_value=(True, 5.0, 0)),
            patch.object(self.mobile, "log_face"),
            patch.object(self.mobile, "log_geofence"),
            patch.object(self.mobile, "log_action"),
            patch.object(self.mobile, "save_compressed_attendance_image", side_effect=fake_save_image),
        ):
            record = self.mobile.check_in(
                worker_id=worker.id,
                latitude=24.7136,
                longitude=46.6753,
                embedding=str([0.1] * 192),
                photo=_make_upload(),
                user=self._user(site.id),
                db=db,
            )

        self.assertEqual(seen_exists, [True])
        self.assertFalse(os.path.exists(expected_temp))
        self.assertEqual(record.status, "checked_in")


if __name__ == "__main__":
    unittest.main()
