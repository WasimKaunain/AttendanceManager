import hmac
import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError
from sqlalchemy.orm import Session
from app.core.security import SECRET_KEY, ALGORITHM, password_fingerprint
from app.db.session import get_db
from app.models.user import User

security = HTTPBearer()


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db),
):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token"
        )

    db_user = get_active_db_user(db, payload)
    authenticated = dict(payload)
    authenticated["_db_user"] = db_user
    return authenticated


def require_admin(user=Depends(get_current_user)):
    if user.get("role") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required"
        )
    return user


def require_site_incharge(user=Depends(get_current_user)):
    """Allow only site_incharge role with an assigned site.

    NOTE: Kept for backward compatibility with the currently deployed APK.
    The newer APK will use `require_site_incharge_unscoped()` + a scoped token
    after selecting a site.
    """
    role = user.get("role")
    if role != "site_incharge":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Site incharge access required"
        )
    if not user.get("site_id"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No site assigned to this account. Contact admin."
        )
    return user


def require_site_incharge_unscoped(user=Depends(get_current_user)):
    """Allow site_incharge role without requiring an assigned site.

    Use this only for endpoints needed before site selection (e.g., listing sites,
    selecting a site with geofence).
    """
    role = user.get("role")
    if role != "site_incharge":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Site incharge access required"
        )
    return user


def require_site_incharge_only(user=Depends(get_current_user)):
    """Alias for explicitness in endpoints that must never allow admin."""
    return require_site_incharge(user)


def require_mobile_user(user=Depends(get_current_user)):
    """Allow mobile access for site_incharge and admin roles.

    NOTE: Kept strict for backward compatibility with the currently deployed APK
    which relies on site_incharge having `site_id` in the token.
    New endpoints for the new APK should use `require_mobile_user_unscoped()`.
    """
    role = user.get("role")
    if role not in {"site_incharge", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admin or site incharge can use mobile APIs"
        )

    if role == "site_incharge" and not user.get("site_id"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No site assigned to this account. Contact admin."
        )
    return user


def require_mobile_user_unscoped(user=Depends(get_current_user)):
    """Allow mobile access for site_incharge/admin even before site selection.

    Intended for the new APK's pre-site-selection endpoints only.
    """
    role = user.get("role")
    if role not in {"site_incharge", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admin or site incharge can use mobile APIs"
        )
    return user


def get_site_id_or_raise(user: dict) -> str:
    """Resolve effective site context for mobile requests.

    Backward compatible behavior:
    - site_incharge (old APK): fixed to JWT `site_id`
    - admin: scoped token uses `selected_site_id` (or `site_id` fallback)

    Forward compatible behavior:
    - site_incharge (new APK): can also use a scoped token with `selected_site_id`
      (we still accept `site_id` for compatibility).
    """
    role = user.get("role")

    if role == "site_incharge":
        site_id = user.get("selected_site_id") or user.get("site_id")
        if not site_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Site incharge must select a site first."
            )
        return site_id

    if role == "admin":
        site_id = user.get("selected_site_id") or user.get("site_id")
        if not site_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Admin must select a site first in mobile app."
            )
        return site_id

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Unsupported role for site-scoped mobile API"
    )


def get_active_db_user(db: Session, current_user: dict) -> User:
    """Resolve and verify the authoritative active User record from the database."""
    cached_user = current_user.get("_db_user")
    if cached_user is not None:
        return cached_user

    sub = current_user.get("sub")
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication subject",
        )
    try:
        user_uuid = uuid.UUID(str(sub))
    except (ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication subject",
        ) from exc

    db_user = db.query(User).filter(User.id == user_uuid).first()
    if not db_user or (db_user.status or "").lower() != "active":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive or no longer exists",
        )

    token_role = current_user.get("role")
    if token_role and db_user.role != token_role:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User role has changed; please log in again",
        )

    token_pv = current_user.get("pv")
    if token_pv is not None:
        current_pv = password_fingerprint(getattr(db_user, "password_hash", "") or "")
        if not hmac.compare_digest(str(token_pv), current_pv):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session invalidated due to password change; please log in again",
            )

    return db_user
