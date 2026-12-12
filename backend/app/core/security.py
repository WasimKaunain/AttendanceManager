from datetime import datetime, timedelta
import hashlib
import os
from jose import jwt
from passlib.context import CryptContext
from app.core.config import load_environment

load_environment()


def _get_secret_key() -> str:
    key = (os.getenv("SECRET_KEY") or "").strip()
    if not key or key == "CHANGE_THIS_LATER":
        raise RuntimeError(
            "SECRET_KEY environment variable must be set to a secure non-default value."
        )
    return key


SECRET_KEY = _get_secret_key()
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 7 days — suitable for a mobile field app

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def password_fingerprint(password_hash: str) -> str:
    """Return a non-sensitive one-way fingerprint of the stored password hash for JWT revocation."""
    return hashlib.sha256((password_hash or "").encode("utf-8")).hexdigest()[:16]


def create_access_token(data: dict, expires_delta: timedelta | None = None):
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
