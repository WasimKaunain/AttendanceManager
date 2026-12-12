import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cryptography.fernet import Fernet
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


class TestCentralizedEnvConfig(unittest.TestCase):
    def test_loads_backend_env_from_repo_root_backend_and_other_dir(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bdir = root / "backend"
            app_core = bdir / "app" / "core"
            app_db = bdir / "app" / "db"
            app_core.mkdir(parents=True)
            app_db.mkdir(parents=True)
            (bdir / "app" / "__init__.py").write_text("")
            (app_core / "__init__.py").write_text("")
            (app_db / "__init__.py").write_text("")

            # Copy config.py, security.py, session.py into the temp tree
            (app_core / "config.py").write_text(
                (BACKEND_DIR / "app" / "core" / "config.py").read_text()
            )
            (app_core / "security.py").write_text(
                (BACKEND_DIR / "app" / "core" / "security.py").read_text()
            )
            (app_db / "session.py").write_text(
                (BACKEND_DIR / "app" / "db" / "session.py").read_text()
            )

            (bdir / ".env").write_text(
                "SECRET_KEY=dummy-env-secret-123\n"
                "DATABASE_URL=sqlite:///:memory:\n"
            )

            other_dir = root / "unrelated_dir"
            other_dir.mkdir()

            base_env = {
                k: v
                for k, v in os.environ.items()
                if k not in {"SECRET_KEY", "DATABASE_URL", "SQL_ECHO"}
            }
            base_env["PYTHONPATH"] = str(bdir)

            script = (
                "from app.core import security; "
                "from app.db import session; "
                "print(security.SECRET_KEY, session.DATABASE_URL, session.SQL_ECHO)"
            )

            for label, cwd in [
                ("repo_root", root),
                ("backend_dir", bdir),
                ("other_dir", other_dir),
            ]:
                with self.subTest(cwd=label):
                    out = subprocess.check_output(
                        [sys.executable, "-c", script],
                        cwd=str(cwd),
                        env=base_env,
                        text=True,
                    ).strip()
                    self.assertEqual(
                        out, "dummy-env-secret-123 sqlite:///:memory: False"
                    )

            # Process-level env var must take precedence over .env
            override_env = dict(base_env)
            override_env["SECRET_KEY"] = "process-level-override"
            out = subprocess.check_output(
                [sys.executable, "-c", script],
                cwd=str(other_dir),
                env=override_env,
                text=True,
            ).strip()
            self.assertEqual(
                out, "process-level-override sqlite:///:memory: False"
            )


class TestPasswordEncryptionAndBackfill(unittest.TestCase):
    def setUp(self):
        self.test_key = Fernet.generate_key().decode("utf-8")

    def test_encrypt_decrypt_round_trip(self):
        from app.core.password_encryption import (
            decrypt_site_incharge_password,
            encrypt_site_incharge_password,
        )

        with patch.dict(os.environ, {"PASSWORD_ENCRYPTION_KEY": self.test_key}):
            token = encrypt_site_incharge_password("SitePass#2026")
            self.assertNotEqual(token, "SitePass#2026")
            self.assertEqual(decrypt_site_incharge_password(token), "SitePass#2026")

    def test_missing_or_invalid_encryption_key_fails(self):
        from app.core.password_encryption import encrypt_site_incharge_password

        env_without_key = {
            k: v for k, v in os.environ.items() if k != "PASSWORD_ENCRYPTION_KEY"
        }
        with patch.dict(os.environ, env_without_key, clear=True):
            with self.assertRaises(RuntimeError):
                encrypt_site_incharge_password("SitePass#2026")

        with patch.dict(os.environ, {"PASSWORD_ENCRYPTION_KEY": "not-a-valid-fernet-key"}):
            with self.assertRaises(RuntimeError):
                encrypt_site_incharge_password("SitePass#2026")

    def test_corrupted_ciphertext_raises_value_error(self):
        from app.core.password_encryption import decrypt_site_incharge_password

        with patch.dict(os.environ, {"PASSWORD_ENCRYPTION_KEY": self.test_key}):
            with self.assertRaises(ValueError):
                decrypt_site_incharge_password("corrupted-ciphertext")

    def test_backfill_existing_plain_passwords_preserves_hash(self):
        from app.core.password_encryption import (
            backfill_site_incharge_passwords,
            decrypt_site_incharge_password,
        )

        engine = create_engine("sqlite:///:memory:")
        with engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE users ("
                    "id TEXT PRIMARY KEY, "
                    "password_hash TEXT NOT NULL, "
                    "plain_password TEXT, "
                    "encrypted_password TEXT)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO users (id, password_hash, plain_password, encrypted_password) "
                    "VALUES ('u1', 'bcrypt-hash-1', 'SecretOne!', NULL), "
                    "('u2', 'bcrypt-hash-2', NULL, NULL)"
                )
            )

            with patch.dict(os.environ, {"PASSWORD_ENCRYPTION_KEY": self.test_key}):
                count = backfill_site_incharge_passwords(conn)
                self.assertEqual(count, 1)

                u1 = conn.execute(
                    text("SELECT password_hash, encrypted_password FROM users WHERE id = 'u1'")
                ).fetchone()
                u2 = conn.execute(
                    text("SELECT password_hash, encrypted_password FROM users WHERE id = 'u2'")
                ).fetchone()

                self.assertEqual(u1[0], "bcrypt-hash-1")
                self.assertIsNotNone(u1[1])
                self.assertEqual(decrypt_site_incharge_password(u1[1]), "SecretOne!")
                self.assertEqual(u2[0], "bcrypt-hash-2")
                self.assertIsNone(u2[1])

    def test_backfill_skips_empty_string_plain_password_and_is_idempotent(self):
        from app.core.password_encryption import (
            backfill_site_incharge_passwords,
            decrypt_site_incharge_password,
        )

        engine = create_engine("sqlite:///:memory:")
        with engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE users ("
                    "id TEXT PRIMARY KEY, "
                    "password_hash TEXT NOT NULL, "
                    "plain_password TEXT, "
                    "encrypted_password TEXT)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO users (id, password_hash, plain_password, encrypted_password) "
                    "VALUES ('u1', 'bcrypt-hash-1', 'SecretOne!', NULL), "
                    "('u_empty', 'bcrypt-hash-empty', '', NULL), "
                    "('u_null', 'bcrypt-hash-null', NULL, NULL)"
                )
            )

            with patch.dict(os.environ, {"PASSWORD_ENCRYPTION_KEY": self.test_key}):
                first_count = backfill_site_incharge_passwords(conn)
                second_count = backfill_site_incharge_passwords(conn)
                self.assertEqual(first_count, 1)
                self.assertEqual(second_count, 0)

                u1 = conn.execute(
                    text("SELECT encrypted_password FROM users WHERE id = 'u1'")
                ).fetchone()
                u_empty = conn.execute(
                    text("SELECT encrypted_password FROM users WHERE id = 'u_empty'")
                ).fetchone()
                self.assertEqual(decrypt_site_incharge_password(u1[0]), "SecretOne!")
                self.assertIsNone(u_empty[0])

                # Simulate Migration 2 normalization + safety check
                conn.execute(
                    text("UPDATE users SET plain_password = NULL WHERE plain_password = ''")
                )
                remaining = conn.execute(
                    text(
                        "SELECT COUNT(*) FROM users "
                        "WHERE plain_password IS NOT NULL AND encrypted_password IS NULL"
                    )
                ).scalar()
                self.assertEqual(remaining, 0)


class TestViewPasswordAPIAndAuth(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fernet_key = Fernet.generate_key().decode("utf-8")
        with (
            patch.dict(
                os.environ,
                {
                    "SECRET_KEY": "unit-test-secret-value",
                    "DATABASE_URL": "postgresql://user:pass@localhost:5432/testdb",
                    "PASSWORD_ENCRYPTION_KEY": cls.fernet_key,
                },
            ),
            patch("sqlalchemy.create_engine", return_value=MagicMock()),
        ):
            import app.api.users as users_api
            import app.core.dependencies as dependencies
            import app.core.security as security
            import app.services.user_service as user_service

            cls.users_api = users_api
            cls.dependencies = dependencies
            cls.security = security
            cls.user_service = user_service

    def test_login_continues_using_bcrypt_password_hash(self):
        pw_hash = self.security.hash_password("CorrectPass123")
        fake_user = SimpleNamespace(
            id=uuid.uuid4(),
            username="site_mgr",
            password_hash=pw_hash,
            status="active",
        )
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = fake_user

        self.assertIs(
            self.user_service.authenticate_user(db, "site_mgr", "CorrectPass123"),
            fake_user,
        )
        self.assertIsNone(
            self.user_service.authenticate_user(db, "site_mgr", "WrongPass")
        )

    def test_get_users_never_contains_plaintext_or_decrypted_passwords(self):
        from app.core.password_encryption import encrypt_site_incharge_password

        with patch.dict(os.environ, {"PASSWORD_ENCRYPTION_KEY": self.fernet_key}):
            enc = encrypt_site_incharge_password("MySiteSecret99")

        u_site = SimpleNamespace(
            id=uuid.uuid4(),
            employee_name="Site Lead",
            username="site1",
            email=None,
            role="site_incharge",
            site_id=uuid.uuid4(),
            status="active",
            plain_password="SHOULD_NOT_BE_EXPOSED",
            encrypted_password=enc,
        )
        db = MagicMock()
        db.query.return_value.all.return_value = [u_site]

        res = self.users_api.get_users(db=db, _={"sub": str(uuid.uuid4()), "role": "admin"})
        self.assertEqual(len(res), 1)
        self.assertNotIn("plain_password", res[0])
        self.assertNotIn("encrypted_password", res[0])
        self.assertNotIn("password", res[0])
        self.assertTrue(res[0]["has_viewable_password"])

    def test_admin_can_view_site_incharge_password_and_logs_audit(self):
        from app.core.password_encryption import encrypt_site_incharge_password

        with patch.dict(os.environ, {"PASSWORD_ENCRYPTION_KEY": self.fernet_key}):
            enc = encrypt_site_incharge_password("InchargePass!1")

            admin_id = uuid.uuid4()
            target_id = uuid.uuid4()
            target_user = SimpleNamespace(
                id=target_id,
                username="site_mgr_1",
                role="site_incharge",
                encrypted_password=enc,
            )
            db = MagicMock()
            db.query.return_value.filter.return_value.first.return_value = target_user

            with patch.object(self.users_api, "log_action") as log_action_mock:
                result = self.users_api.view_user_password(
                    user_id=target_id,
                    response=MagicMock(),
                    db=db,
                    current_admin={"sub": str(admin_id), "role": "admin", "name": "Super Admin"},
                )

            self.assertEqual(result["user_id"], target_id)
            self.assertEqual(result["username"], "site_mgr_1")
            self.assertEqual(result["password"], "InchargePass!1")

            log_action_mock.assert_called_once()
            kwargs = log_action_mock.call_args.kwargs
            self.assertEqual(kwargs["action"], "view_password")
            self.assertEqual(kwargs["entity_type"], "user")
            self.assertEqual(kwargs["entity_id"], str(target_id))
            self.assertEqual(kwargs["performed_by"], admin_id)
            self.assertNotIn("InchargePass!1", kwargs["details"])

    def test_unauthorized_user_cannot_view_passwords(self):
        with self.assertRaises(HTTPException) as ctx:
            self.dependencies.require_admin({"sub": str(uuid.uuid4()), "role": "site_incharge"})
        self.assertEqual(ctx.exception.status_code, 403)

    def test_cannot_view_admin_password_or_missing_or_invalid_encrypted_password(self):
        admin_user = SimpleNamespace(
            id=uuid.uuid4(),
            username="admin1",
            role="admin",
            encrypted_password=None,
        )
        missing_pw_user = SimpleNamespace(
            id=uuid.uuid4(),
            username="site_no_pw",
            role="site_incharge",
            encrypted_password=None,
        )
        bad_pw_user = SimpleNamespace(
            id=uuid.uuid4(),
            username="site_bad_pw",
            role="site_incharge",
            encrypted_password="bad-token",
        )

        admin_ctx = {"sub": str(uuid.uuid4()), "role": "admin", "name": "Admin"}

        for user_obj, expected_status in [
            (admin_user, 403),
            (missing_pw_user, 404),
            (bad_pw_user, 500),
        ]:
            db = MagicMock()
            db.query.return_value.filter.return_value.first.return_value = user_obj
            with patch.dict(os.environ, {"PASSWORD_ENCRYPTION_KEY": self.fernet_key}):
                with self.assertRaises(HTTPException) as ctx:
                    self.users_api.view_user_password(
                        user_id=user_obj.id,
                        response=MagicMock(),
                        db=db,
                        current_admin=admin_ctx,
                    )
                self.assertEqual(ctx.exception.status_code, expected_status)

    def test_http_view_password_sets_no_cache_headers(self):
        from app.core.password_encryption import encrypt_site_incharge_password

        with patch.dict(os.environ, {"PASSWORD_ENCRYPTION_KEY": self.fernet_key}):
            enc = encrypt_site_incharge_password("HttpPass!2026")
            admin_id = uuid.uuid4()
            target_id = uuid.uuid4()
            target_user = SimpleNamespace(
                id=target_id,
                username="site_http_1",
                role="site_incharge",
                encrypted_password=enc,
            )
            db = MagicMock()
            db.query.return_value.filter.return_value.first.return_value = target_user

            test_app = FastAPI()
            test_app.include_router(self.users_api.router)
            test_app.dependency_overrides[self.users_api.get_db] = lambda: db
            test_app.dependency_overrides[self.users_api.require_admin] = lambda: {
                "sub": str(admin_id),
                "role": "admin",
                "name": "Admin",
            }

            client = TestClient(test_app)
            with patch.object(self.users_api, "log_action"):
                resp = client.get(f"/users/{target_id}/password")

            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.headers.get("cache-control"), "no-store")
            self.assertEqual(resp.headers.get("pragma"), "no-cache")
            self.assertEqual(resp.json()["password"], "HttpPass!2026")


if __name__ == "__main__":
    unittest.main()
