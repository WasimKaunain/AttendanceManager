import os
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import text
from app.core.config import load_environment

load_environment()


def get_password_fernet() -> Fernet:
    """Return a Fernet instance configured from PASSWORD_ENCRYPTION_KEY."""
    raw_key = (os.getenv("PASSWORD_ENCRYPTION_KEY") or "").strip()
    if not raw_key:
        raise RuntimeError(
            "PASSWORD_ENCRYPTION_KEY environment variable must be set to a valid Fernet key."
        )
    try:
        return Fernet(raw_key.encode("utf-8"))
    except Exception as exc:
        raise RuntimeError(
            "PASSWORD_ENCRYPTION_KEY is not a valid Fernet key."
        ) from exc


def encrypt_site_incharge_password(plain_password: str) -> str:
    """Encrypt a site-incharge password using Fernet."""
    if not plain_password:
        raise ValueError("Password to encrypt must not be empty.")
    fernet = get_password_fernet()
    return fernet.encrypt(plain_password.encode("utf-8")).decode("utf-8")


def decrypt_site_incharge_password(encrypted_password: str) -> str:
    """Decrypt a Fernet-encrypted site-incharge password."""
    if not encrypted_password:
        raise ValueError("Encrypted password must not be empty.")
    fernet = get_password_fernet()
    try:
        return fernet.decrypt(encrypted_password.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Failed to decrypt stored password.") from exc


def backfill_site_incharge_passwords(connection) -> int:
    """Encrypt all existing non-null plain_password rows into encrypted_password.

    Requires PASSWORD_ENCRYPTION_KEY to be configured and valid before encrypting.
    Returns the number of rows encrypted.
    """
    fernet = get_password_fernet()

    rows = connection.execute(
        text(
            "SELECT id, plain_password FROM users "
            "WHERE plain_password IS NOT NULL "
            "AND plain_password != '' "
            "AND encrypted_password IS NULL"
        )
    ).fetchall()

    updated = 0
    for row in rows:
        user_id = row[0]
        plain_pw = row[1]
        encrypted = fernet.encrypt(plain_pw.encode("utf-8")).decode("utf-8")
        connection.execute(
            text("UPDATE users SET encrypted_password = :enc WHERE id = :id"),
            {"enc": encrypted, "id": user_id},
        )
        updated += 1

    remaining = connection.execute(
        text(
            "SELECT COUNT(*) FROM users "
            "WHERE plain_password IS NOT NULL "
            "AND plain_password != '' "
            "AND encrypted_password IS NULL"
        )
    ).scalar()

    if remaining and int(remaining) > 0:
        raise RuntimeError(
            f"Password backfill verification failed: {remaining} row(s) remain unencrypted."
        )

    return updated
