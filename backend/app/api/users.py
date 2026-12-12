from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session
from uuid import UUID

from app.db.session import SessionLocal
from app.models.user import User
from app.schemas.user import UserCreate, UserUpdate, UserResponse, UserPasswordResponse
from app.core.security import hash_password
from app.core.password_encryption import (
    encrypt_site_incharge_password,
    decrypt_site_incharge_password,
)
from app.core.dependencies import require_admin
from app.services.audit_service import log_action

router = APIRouter(prefix="/users", tags=["Users"])


from app.db.session import get_db


def _audit_user(user: dict) -> dict:
    return {
        "performed_by": UUID(user["sub"]) if user.get("sub") else None,
        "performed_by_name": user.get("name") or user.get("sub", "Unknown"),
        "performed_by_role": user.get("role", "admin"),
    }


def _serialize_user(user: User) -> dict:
    return {
        "id": user.id,
        "employee_name": user.employee_name,
        "username": user.username,
        "email": user.email,
        "role": user.role,
        "site_id": user.site_id,
        "status": user.status,
        "has_viewable_password": (
            user.role == "site_incharge"
            and bool(getattr(user, "encrypted_password", None))
        ),
    }


@router.get("", response_model=list[UserResponse])
def get_users(
    db: Session = Depends(get_db),
    _: dict = Depends(require_admin)
):
    users = db.query(User).all()
    return [_serialize_user(u) for u in users]


@router.post("", response_model=UserResponse)
def create_user(data: UserCreate, db: Session = Depends(get_db), current_admin: dict = Depends(require_admin)):
    # Username uniqueness
    existing = db.query(User).filter(User.username == data.username).first()
    if existing:
        raise HTTPException(status_code=400, detail="Username already exists")

    # Admin must have an email
    if data.role.lower() == "admin" and not data.email:
        raise HTTPException(status_code=400, detail="Email is required for admin users")

    # Email uniqueness (if provided)
    if data.email:
        email_exists = db.query(User).filter(User.email == data.email).first()
        if email_exists:
            raise HTTPException(status_code=400, detail="Email already in use")

    role_lower = data.role.lower()
    encrypted_pw = (
        encrypt_site_incharge_password(data.password)
        if role_lower != "admin"
        else None
    )

    new_user = User(
        employee_name=data.employee_name,
        username=data.username,
        email=data.email,
        password_hash=hash_password(data.password),
        encrypted_password=encrypted_pw,
        role=role_lower,
        site_id=data.site_id if role_lower != "admin" else None,
        status=data.status
    )

    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    log_action(
        db=db,
        action="create",
        entity_type="user",
        entity_id=new_user.id,
        details=f"User {new_user.username} created",
        **_audit_user(current_admin),
    )
    return _serialize_user(new_user)


@router.patch("/{user_id}", response_model=UserResponse)
def update_user(user_id: UUID, data: UserUpdate, db: Session = Depends(get_db), current_admin: dict = Depends(require_admin)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    # An admin can only edit another admin's profile if it is their own
    if user.role == "admin" and str(user.id) != current_admin.get("sub"):
        raise HTTPException(
            status_code=403,
            detail="You cannot edit another admin's profile"
        )

    if data.username:
        user.username = data.username

    if data.employee_name is not None:
        user.employee_name = data.employee_name

    if data.email is not None:
        # Check uniqueness (ignore own email)
        if data.email:
            clash = db.query(User).filter(User.email == data.email, User.id != user_id).first()
            if clash:
                raise HTTPException(status_code=400, detail="Email already in use")
        user.email = data.email or None

    if data.role:
        user.role = data.role.lower()
        if user.role == "admin":
            user.encrypted_password = None

    if data.site_id is not None:
        user.site_id = data.site_id

    if data.status:
        user.status = data.status

    if data.password:
        user.password_hash = hash_password(data.password)
        if user.role != "admin":
            user.encrypted_password = encrypt_site_incharge_password(data.password)
        else:
            user.encrypted_password = None

    db.commit()
    db.refresh(user)
    log_action(
        db=db,
        action="update",
        entity_type="user",
        entity_id=user.id,
        details=f"User {user.username} updated",
        **_audit_user(current_admin),
    )
    return _serialize_user(user)


@router.get("/{user_id}/password", response_model=UserPasswordResponse)
def view_user_password(
    user_id: UUID,
    response: Response,
    db: Session = Depends(get_db),
    current_admin: dict = Depends(require_admin),
):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.role != "site_incharge":
        raise HTTPException(
            status_code=403,
            detail="Password viewing is only available for site_incharge accounts",
        )

    if not user.encrypted_password:
        raise HTTPException(
            status_code=404,
            detail="No encrypted password stored for this user. Reset password to record it.",
        )

    try:
        decrypted_password = decrypt_site_incharge_password(user.encrypted_password)
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Unable to decrypt stored password.",
        )

    log_action(
        db=db,
        action="view_password",
        entity_type="user",
        entity_id=str(user.id),
        details=f"Viewed password for site_incharge {user.username}",
        **_audit_user(current_admin),
    )

    return {
        "user_id": user.id,
        "username": user.username,
        "password": decrypted_password,
    }


@router.delete("/{user_id}")
def delete_user(
    user_id: UUID,
    db: Session = Depends(get_db),
    current_admin: dict = Depends(require_admin)
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.role == "admin":
        raise HTTPException(status_code=403, detail="Admin users cannot be deleted")

    db.delete(user)
    db.commit()

    log_action(
        db=db,
        action="delete",
        entity_type="user",
        entity_id=user.id,
        details=f"User {user.username} deleted",
        **_audit_user(current_admin),
    )

    return {"message": "User deleted successfully"}
