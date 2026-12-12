"""
In-memory OTP store (thread-safe).
Each entry: { email -> {"otp": str, "expires_at": datetime, "verified": bool, "failed_attempts": int} }
OTPs are valid for 10 minutes and invalidated after 5 failed verification attempts.
"""
from datetime import datetime, timedelta
import hmac
import secrets
import threading

OTP_TTL_MINUTES = 10
MAX_OTP_ATTEMPTS = 5

_lock = threading.Lock()
_store: dict[str, dict] = {}


def generate_otp() -> str:
    """Return a cryptographically random 6-digit numeric OTP (preserving leading zeros)."""
    return f"{secrets.randbelow(1_000_000):06d}"


def save_otp(email: str, otp: str) -> None:
    key = email.strip().lower()
    with _lock:
        _store[key] = {
            "otp": otp,
            "expires_at": datetime.utcnow() + timedelta(minutes=OTP_TTL_MINUTES),
            "verified": False,
            "failed_attempts": 0,
        }


def verify_otp(email: str, otp: str) -> bool:
    """
    Returns True and marks as verified if OTP matches, is not expired, and is not already verified.
    Invalidates the OTP after MAX_OTP_ATTEMPTS failed attempts.
    """
    key = email.strip().lower()
    with _lock:
        entry = _store.get(key)
        if not entry:
            return False
        if datetime.utcnow() > entry["expires_at"]:
            _store.pop(key, None)
            return False
        if entry.get("verified", False):
            return False
        if not hmac.compare_digest(str(entry["otp"]), str(otp)):
            entry["failed_attempts"] = entry.get("failed_attempts", 0) + 1
            if entry["failed_attempts"] >= MAX_OTP_ATTEMPTS:
                _store.pop(key, None)
            return False
        entry["verified"] = True
        return True


def is_verified(email: str) -> bool:
    """Check whether this email has a verified (but not yet consumed) OTP."""
    key = email.strip().lower()
    with _lock:
        entry = _store.get(key)
        if not entry:
            return False
        if datetime.utcnow() > entry["expires_at"]:
            _store.pop(key, None)
            return False
        return bool(entry.get("verified", False))


def consume_otp(email: str) -> None:
    """Remove the OTP after a successful password reset or failed delivery."""
    key = email.strip().lower()
    with _lock:
        _store.pop(key, None)
