from fastapi import APIRouter, Depends, Query, UploadFile, File, HTTPException, Form
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from sqlalchemy import or_, func
from app.db.session import SessionLocal
from app.services.attendance_response_service import serialize_attendance
from app.services.audit_service import log_action
from app.services.geofence import is_within_geofence
from app.services.face_service import is_same_person, cosine_similarity
from app.services.debug_logger import log_face, log_geofence
from app.services.upload_validation import read_limited_upload_sync, validate_image_bytes
import uuid, os, json, pytz, math, logging
from datetime import datetime, date, timedelta, timezone
from app.models.worker import Worker
from app.models.site import Site
from app.models.attendance import AttendanceRecord
from app.models.debug_log import FaceLog
from app.core.dependencies import (
    get_active_db_user,
    get_site_id_or_raise,
    require_admin,
    require_mobile_user,
)
from app.core.rate_limiter import rate_limit_dependency
from app.core.security import create_access_token, password_fingerprint
from app.schemas.mobile import (
    MobileWorkerResponse,
    LocationRequest,
    GeofenceResponse,
    FaceEnrollResponse,
    MobileAttendanceResponse,
    MobileOfflineSyncResponse,
    EmbeddingPayload,
    MobileSiteOption,
    AdminSelectSiteRequest,
    AdminSelectSiteResponse,
    MobileWorkerPhotoResponse,
)
from app.services.image_service import save_compressed_attendance_image, format_site_folder
from app.services.r2 import upload_file_to_r2, generate_presigned_download_url, s3, R2_BUCKET
from app.services.worker_photo_service import resolve_worker_profile_photo_key
from app.services.image_service_failed import save_compressed_failed_face_image
from uuid import UUID as _UUID

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/mobile", tags=["Mobile"])

DEFAULT_OFFLINE_MAX_FUTURE_SKEW_SECONDS = 300
DEFAULT_OFFLINE_MAX_AGE_DAYS = 30


def _positive_int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if raw:
        try:
            value = int(raw)
            if value > 0:
                return value
        except ValueError:
            pass
    return default


def _parse_and_validate_offline_timestamp(device_time_utc: str) -> datetime:
    """Strictly parse ISO-8601 device_time_utc to UTC-naive and enforce skew/age bounds."""
    raw = (device_time_utc or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="device_time_utc is required")
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid device_time_utc timestamp") from exc

    if dt.tzinfo is not None:
        utc_dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    else:
        utc_dt = dt

    now_utc = datetime.utcnow()
    max_future_seconds = _positive_int_env(
        "OFFLINE_MAX_FUTURE_SKEW_SECONDS", DEFAULT_OFFLINE_MAX_FUTURE_SKEW_SECONDS
    )
    max_age_days = _positive_int_env("OFFLINE_MAX_AGE_DAYS", DEFAULT_OFFLINE_MAX_AGE_DAYS)

    if utc_dt > now_utc + timedelta(seconds=max_future_seconds):
        raise HTTPException(status_code=400, detail="device_time_utc is too far in the future")
    if utc_dt < now_utc - timedelta(days=max_age_days):
        raise HTTPException(status_code=400, detail="device_time_utc is older than allowed offline window")
    return utc_dt


def _write_validated_photo_temp(photo: UploadFile) -> str:
    """Validate uploaded image size/content/MIME before writing a temporary file."""
    raw_bytes = read_limited_upload_sync(photo)
    validated = validate_image_bytes(raw_bytes, declared_content_type=photo.content_type)
    temp_path = f"/tmp/{uuid.uuid4()}{validated.extension}"
    with open(temp_path, "wb") as buffer:
        buffer.write(validated.file_bytes)
    return temp_path


def _cleanup_temp_file(temp_path: str | None) -> None:
    if not temp_path:
        return
    try:
        if os.path.exists(temp_path):
            os.remove(temp_path)
    except Exception:
        pass


def _cleanup_new_r2_object(object_key: str | None) -> None:
    if not object_key:
        return
    try:
        s3.delete_object(Bucket=R2_BUCKET, Key=object_key)
    except Exception:
        logger.warning("Failed to clean up newly uploaded R2 object after DB rollback")


def serialize_worker_mobile(w, role: str):
    data = {
        "id": w.id,
        "full_name": w.full_name,
        "mobile": w.mobile,
        "role": w.role,
        "type": w.type,
        "status": w.status,
        "joining_date": str(w.joining_date) if w.joining_date else None,
        "photo_url": w.photo_url,
        "shift_id": str(w.shift_id) if w.shift_id else None,
    }

    # 🔐 Role-based salary visibility
    if role == "admin":
        data.update({
            "daily_rate": w.daily_rate,
            "hourly_rate": w.hourly_rate,
            "monthly_salary": w.monthly_salary,
        })

    return data

from app.db.session import get_db


def _audit_mobile(user: dict) -> dict:
    """Extract audit fields from a mobile JWT payload (admin or site_incharge)."""
    return {
        "performed_by": _UUID(user["sub"]) if user.get("sub") else None,
        "performed_by_name": user.get("name") or user.get("sub", "Unknown"),
        "performed_by_role": user.get("role") or "unknown",
    }


# --------------------------------------------------
# ADMIN SITE SELECTION
# --------------------------------------------------
@router.get("/admin/sites", response_model=list[MobileSiteOption])
def get_admin_mobile_sites(user=Depends(require_admin),db: Session = Depends(get_db)):
    sites = (db.query(Site).filter(Site.status == "active", Site.is_deleted == False).order_by(Site.name.asc()).all())
    return sites


@router.post("/admin/select-site", response_model=AdminSelectSiteResponse)
def admin_select_site(data: AdminSelectSiteRequest,user=Depends(require_admin),db: Session = Depends(get_db)):
    site = db.query(Site).filter(Site.id == data.site_id,Site.status == "active",Site.is_deleted == False,).first()

    if not site:
        raise HTTPException(status_code=404, detail="Active site not found")

    inside, _, _ = is_within_geofence(
        data.latitude,
        data.longitude,
        site.latitude,
        site.longitude,
        site.geofence_radius,
        boundary_type=getattr(site, "boundary_type", "circle"),
        polygon_coords=getattr(site, "polygon_coords", None),
    )
    if not inside:
        raise HTTPException(status_code=403, detail="Outside geofence for selected site")

    token_data = {
        "sub": user.get("sub"),
        "role": "admin",
        "name": user.get("name") or "Admin",
        "selected_site_id": str(site.id),
        "selected_site_name": site.name,
        # Also set site_id/site_name for backward compatibility with existing mobile code.
        "site_id": str(site.id),
        "site_name": site.name,
    }
    if user.get("pv") is not None:
        token_data["pv"] = user["pv"]

    scoped_token = create_access_token(token_data)

    return {
        "access_token": scoped_token,
        "role": "admin",
        "selected_site_id": str(site.id),
        "selected_site_name": site.name,
    }


# --------------------------------------------------
# V2 SITE SELECTION (admin + site_incharge, no user.site_id required)
# --------------------------------------------------
from app.core.dependencies import require_mobile_user_unscoped


@router.get("/v2/sites", response_model=list[MobileSiteOption])
def get_mobile_sites_v2(user=Depends(require_mobile_user_unscoped), db: Session = Depends(get_db)):
    """List active sites (for both admin and site_incharge).

    This endpoint is for the new APK flow where site_incharge is not bound to a site.
    """
    sites = (
        db.query(Site)
        .filter(Site.status == "active", Site.is_deleted == False)
        .order_by(Site.name.asc())
        .all()
    )
    return sites


@router.post("/v2/select-site", response_model=AdminSelectSiteResponse)
def select_site_v2(
    data: AdminSelectSiteRequest,
    user=Depends(require_mobile_user_unscoped),
    db: Session = Depends(get_db),
):
    """Validate user authorization and geofence, then return a scoped JWT."""
    db_user = get_active_db_user(db, user)
    role = db_user.role
    if role not in {"admin", "site_incharge"}:
        raise HTTPException(status_code=403, detail="Invalid role")

    if role == "site_incharge" and db_user.site_id is not None and str(data.site_id) != str(db_user.site_id):
        raise HTTPException(status_code=403, detail="Not authorized to select this site")

    site = (
        db.query(Site)
        .filter(
            Site.id == data.site_id,
            Site.status == "active",
            Site.is_deleted == False,
        )
        .first()
    )

    if not site:
        raise HTTPException(status_code=404, detail="Active site not found")

    inside, _, _ = is_within_geofence(
        data.latitude,
        data.longitude,
        site.latitude,
        site.longitude,
        site.geofence_radius,
        boundary_type=getattr(site, "boundary_type", "circle"),
        polygon_coords=getattr(site, "polygon_coords", None),
    )

    if not inside:
        raise HTTPException(status_code=403, detail="Outside geofence for selected site")

    token_data = {
        "sub": str(db_user.id),
        "role": role,
        "name": db_user.employee_name or user.get("name") or ("Admin" if role == "admin" else "Site Incharge"),
        "selected_site_id": str(site.id),
        "selected_site_name": site.name,
        # Backward compatibility
        "site_id": str(site.id),
        "site_name": site.name,
    }
    if getattr(db_user, "password_hash", None):
        token_data["pv"] = password_fingerprint(db_user.password_hash)
    elif user.get("pv") is not None:
        token_data["pv"] = user["pv"]

    scoped_token = create_access_token(token_data)

    return {
        "access_token": scoped_token,
        "role": role,
        "selected_site_id": str(site.id),
        "selected_site_name": site.name,
    }


# --------------------------------------------------
# SITE DASHBOARD STATS
# --------------------------------------------------
@router.get("/dashboard/stats")
def get_site_dashboard_stats(user=Depends(require_mobile_user),db: Session = Depends(get_db)):
    site_id = get_site_id_or_raise(user)
    
    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        raise HTTPException(400, "Invalid Site")
    
    tz = pytz.timezone(site.timezone)
    today = datetime.now(tz).date()

    total_workers = db.query(Worker).filter(Worker.site_id == site_id,Worker.is_deleted == False).count()

    active_workers = db.query(Worker).filter(Worker.site_id == site_id,Worker.status == "active",Worker.is_deleted == False).count()

    present_today = db.query(AttendanceRecord).filter(AttendanceRecord.check_in_site_id == site_id,AttendanceRecord.date == today,AttendanceRecord.check_in_time.isnot(None)).count()

    absent_today = max(active_workers - present_today, 0)

    checked_out_today = db.query(AttendanceRecord).filter(AttendanceRecord.check_in_site_id == site_id,AttendanceRecord.date == today,AttendanceRecord.check_out_time.isnot(None)).count()

    # Workers with no face enrolled yet
    unenrolled_count = db.query(Worker).filter(Worker.site_id == site_id,Worker.status == "active",Worker.is_deleted == False,Worker.face_embedding == None).count()

    site = db.query(Site).filter(Site.id == site_id).first()
    site_name = site.name if site else "Unknown Site"

    return {
        "site_name": site_name,
        "total_workers": total_workers,
        "active_workers": active_workers,
        "present_today": present_today,
        "absent_today": absent_today,
        "checked_out_today": checked_out_today,
        "unenrolled_count": unenrolled_count,
    }


# --------------------------------------------------
# SITE WEEKLY ATTENDANCE CHART
# --------------------------------------------------
@router.get("/dashboard/weekly")
def get_site_weekly_attendance(user=Depends(require_mobile_user),db: Session = Depends(get_db)):
    
    site_id = get_site_id_or_raise(user)

    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        raise HTTPException(400, "Invalid Site")
    
    today = datetime.now(pytz.timezone(site.timezone)).date()

    week_start = today - timedelta(days=6)

    present_results = (db.query(AttendanceRecord.date, func.count(AttendanceRecord.id)).filter(AttendanceRecord.check_in_site_id == site_id,AttendanceRecord.date >= week_start,AttendanceRecord.check_in_time.isnot(None)).group_by(AttendanceRecord.date).all())

    present_map = {r[0]: r[1] for r in present_results}

    # active workers count for absent calculation
    active_workers = db.query(Worker).filter(Worker.site_id == site_id,Worker.status == "active",Worker.is_deleted == False).count()

    response = []
    for i in range(7):
        d = week_start + timedelta(days=i)
        present = present_map.get(d, 0)
        response.append({
            "day": d.strftime("%a"),
            "date": d.strftime("%d %b"),
            "present": present,
            "absent": max(active_workers - present, 0),
        })

    return response


# --------------------------------------------------
# RECENT ACTIVITY (last 8 events for this site)
# --------------------------------------------------

@router.get("/dashboard/recent-activity")
def get_site_recent_activity(user=Depends(require_mobile_user),db: Session = Depends(get_db)):
    site_id = get_site_id_or_raise(user)

    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        raise HTTPException(400, "Invalid site")

    records = (db.query(AttendanceRecord, Worker).join(Worker, Worker.id == AttendanceRecord.worker_id).filter(AttendanceRecord.check_in_site_id == site_id).order_by(AttendanceRecord.check_in_time.desc()).limit(8).all())

    result = []
    for r, worker in records:
        obj = serialize_attendance(r, site.timezone)

        result.append({
            "worker_id":   r.worker_id,
            "worker_name": worker.full_name if worker else "Unknown",
            "date":        str(obj.date),   # already local
            "check_in_time":  obj.check_in_time.strftime("%I:%M %p") if obj.check_in_time else None,
            "check_out_time": obj.check_out_time.strftime("%I:%M %p") if obj.check_out_time else None,
            "status":      obj.status,
            "total_hours": round(obj.total_hours, 1) if obj.total_hours else None,
        })

    return result


# --------------------------------------------------
# WORKERS LIST (all workers across all sites, with today's attendance status)
# --------------------------------------------------
@router.get("/site-workers")
def get_site_workers(search: str | None = Query(None),status: str | None = Query(None),user=Depends(require_mobile_user),db: Session = Depends(get_db)):

    site_id = get_site_id_or_raise(user)
    role   = user.get("role")
    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        raise HTTPException(400, "Invalid site")
    today = datetime.now(pytz.timezone(site.timezone)).date()

    # List ALL workers regardless of site — site incharge can work with any worker
    query = db.query(Worker).filter(Worker.is_deleted == False)

    if search:
        query = query.filter(or_(Worker.full_name.ilike(f"%{search}%"),Worker.mobile.ilike(f"%{search}%"),Worker.id.ilike(f"%{search}%")))

    if status:
        query = query.filter(Worker.status == status)

    workers = query.order_by(Worker.full_name).all()

    # Batch-fetch today's attendance for all returned workers — avoids N+1 queries
    worker_ids = [w.id for w in workers]
    today_attendances = {}
    if worker_ids:
        att_rows = db.query(AttendanceRecord).filter(AttendanceRecord.worker_id.in_(worker_ids),AttendanceRecord.date == today).all()
        today_attendances = {a.worker_id: a for a in att_rows}

    result = []
    for w in workers:
        attendance = today_attendances.get(w.id)

        if attendance and attendance.check_in_time:
            today_status = "checked_out" if attendance.check_out_time else "present"
        else:
            today_status = "absent"

        worker_data = serialize_worker_mobile(w, role)
        worker_data["today_status"] = today_status

        result.append(worker_data)

    return result


# --------------------------------------------------
# WORKER PROFILE PHOTO (SIGNED URL)
# --------------------------------------------------
@router.get("/workers/{worker_id}/photo", response_model=MobileWorkerPhotoResponse)
def get_mobile_worker_photo(
    worker_id: str,
    user=Depends(require_mobile_user),
    db: Session = Depends(get_db)
):
    worker = db.query(Worker).filter(Worker.id == worker_id,Worker.is_deleted == False).first()

    if not worker:
        raise HTTPException(status_code=404, detail="Worker not found")

    photo_key = resolve_worker_profile_photo_key(worker, db)
    if not photo_key:
        raise HTTPException(status_code=404, detail="Photo not found")

    return {"url": generate_presigned_download_url(photo_key)}


# --------------------------------------------------
# SITE ATTENDANCE LIST (with filters)
# --------------------------------------------------
@router.get("/site-attendance")
def get_site_attendance(
    worker_name: str | None = Query(None),
    date_from: str | None = Query(None),   # YYYY-MM-DD
    date_to: str | None = Query(None),     # YYYY-MM-DD
    sort_order: str = Query("desc"),       # "asc" | "desc"
    user=Depends(require_mobile_user),
    db: Session = Depends(get_db)
):
    site_id = get_site_id_or_raise(user)
    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        raise HTTPException(400, "Invalid site")


    # Include attendance where this site handled either check-in or check-out.
    query = (db.query(AttendanceRecord, Worker).join(Worker, Worker.id == AttendanceRecord.worker_id).filter(or_(AttendanceRecord.check_in_site_id == site_id,AttendanceRecord.check_out_site_id == site_id,)))

    if worker_name:
        query = query.filter(Worker.full_name.ilike(f"%{worker_name}%"))

    if date_from:
        try:
            query = query.filter(AttendanceRecord.date >= date.fromisoformat(date_from))
        except ValueError:
            pass

    if date_to:
        try:
            query = query.filter(AttendanceRecord.date <= date.fromisoformat(date_to))
        except ValueError:
            pass

    if sort_order == "asc":
        query = query.order_by(AttendanceRecord.date.asc(), AttendanceRecord.check_in_time.asc())
    else:
        query = query.order_by(AttendanceRecord.date.desc(), AttendanceRecord.check_in_time.desc())

    rows = query.all()

    result = []
    for r, w in rows:
        obj = serialize_attendance(r, site.timezone)
        result.append({
            "id": str(r.id),
            "worker_id": r.worker_id,
            "worker_name": w.full_name if w else "Unknown",
            "date": str(obj.date),
            "check_in_time": obj.check_in_time.strftime("%I:%M %p") if obj.check_in_time else None,
            "check_out_time": obj.check_out_time.strftime("%I:%M %p") if obj.check_out_time else None,
            "status": obj.status,
            "total_hours": round(obj.total_hours, 1) if obj.total_hours else None,
            "geofence_valid": r.geofence_valid,
        })

    return result

@router.get("/workers/{worker_id}/attendance")
def get_worker_attendance(
    worker_id: str,
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    user=Depends(require_mobile_user),
    db: Session = Depends(get_db)
):
    worker = (db.query(Worker).filter(Worker.id == worker_id).first())

    if not worker:
        raise HTTPException(404, "Worker not found")

    query = (db.query(AttendanceRecord).filter(AttendanceRecord.worker_id == worker_id))

    if date_from:
        try:
            query = query.filter(AttendanceRecord.date >= date.fromisoformat(date_from))
        except ValueError:
            pass

    if date_to:
        try:
            query = query.filter(AttendanceRecord.date <= date.fromisoformat(date_to))
        except ValueError:
            pass

    query = query.order_by(AttendanceRecord.date.desc(), AttendanceRecord.check_in_time.desc())
    rows = query.all()
    result = []

    for r in rows:

        site_id = (r.check_in_site_id or r.check_out_site_id)

        site = (db.query(Site).filter(Site.id == site_id).first())

        timezone = (site.timezone if site else "Asia/Kolkata")

        obj = serialize_attendance(r, timezone)

        result.append({
            "id": str(r.id),
            "worker_id": r.worker_id,
            "worker_name": worker.full_name,
            "date": str(obj.date),
            "check_in_time":
                obj.check_in_time.strftime("%I:%M %p")
                if obj.check_in_time else None,
            "check_out_time":
                obj.check_out_time.strftime("%I:%M %p")
                if obj.check_out_time else None,
            "status": obj.status,
            "total_hours":
                round(obj.total_hours, 1)
                if obj.total_hours else None,
            "geofence_valid": r.geofence_valid,
        })

    return result

# --------------------------------------------------
# ENROLL FACE
# --------------------------------------------------

@router.post("/enroll-face/{worker_id}", response_model=FaceEnrollResponse)
def enroll_face(
    worker_id: str,
    embedding: str = Form(...),  # JSON string
    photo: UploadFile = File(...),
    user=Depends(require_mobile_user),
    db: Session = Depends(get_db)
):
    try:
        embedding_list = json.loads(embedding)
        payload = EmbeddingPayload(embedding=embedding_list)
    except:
        raise HTTPException(400, "Invalid embedding format")


    worker = db.query(Worker).filter(Worker.id == worker_id).first()

    if not worker:
        raise HTTPException(status_code=404, detail="Worker not found")
    if getattr(worker, "is_deleted", False):
        raise HTTPException(status_code=403, detail="Worker is deleted and cannot be enrolled")
    if (getattr(worker, "status", "active") or "").lower() != "active":
        raise HTTPException(status_code=403, detail="Worker is inactive and cannot be enrolled")

    # Site incharge can enroll any worker regardless of which site they belong to
    site = db.query(Site).filter(Site.id == worker.site_id).first()
    if not site:
        raise HTTPException(status_code=404, detail="Site not found")
    site_folder = format_site_folder(site.name)

    # Save enrolled image after validating size and actual image content
    raw_bytes = read_limited_upload_sync(photo)
    validated = validate_image_bytes(raw_bytes, declared_content_type=photo.content_type)
    object_key = f"{site_folder}/{worker.id}/Assets/profile{validated.extension}"

    upload_file_to_r2(
        file_bytes=validated.file_bytes,
        object_key=object_key,
        content_type=validated.content_type,
    )
    
    worker.face_embedding = payload.embedding
    worker.photo_url = object_key

    db.commit()

    log_action(
        db=db,
        action="face_enrolled",
        entity_type="worker",
        entity_id=worker.id,
        details=f"Worker {worker.full_name} face enrolled via mobile app",
        **_audit_mobile(user),
    )

    return {"message": "Face enrolled successfully"}


@router.get("/workers", response_model=list[MobileWorkerResponse])
def get_workers(
    search: str | None = Query(None),
    user=Depends(require_mobile_user),
    db: Session = Depends(get_db)
):
    # List ALL workers across all sites — site incharge can work with any worker
    query = db.query(Worker).filter(Worker.status == 'active')

    if search:
        query = query.filter(or_(Worker.full_name.ilike(f"%{search}%"),Worker.mobile.ilike(f"%{search}%"),Worker.id.ilike(f"%{search}%")))

    return query.all()


@router.post("/verify-geofence", response_model=GeofenceResponse)
def verify_geofence(data: LocationRequest, user=Depends(require_mobile_user), db: Session = Depends(get_db)):
    site_id = get_site_id_or_raise(user)

    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        return GeofenceResponse(inside=False, site_id=None, site_name=None)

    logger.debug("[GEOFENCE DEBUG] Site: %s", site.name)
    logger.debug("[GEOFENCE DEBUG] Site radius=%sm, boundary_type=%s", site.geofence_radius, site.boundary_type)

    inside, distance_m, poly_pts = is_within_geofence(
        data.latitude, data.longitude,
        site.latitude, site.longitude,
        site.geofence_radius,
        boundary_type=getattr(site, "boundary_type", "circle"),
        polygon_coords=getattr(site, "polygon_coords", None),
    )

    log_geofence(
        event_type="verify_geofence",
        worker_id="N/A",
        worker_name="N/A",
        site_id=str(site.id),
        site_name=site.name,
        boundary_type=site.boundary_type,
        site_lat=site.latitude,
        site_lng=site.longitude,
        worker_lat=data.latitude,
        worker_lng=data.longitude,
        distance_m=distance_m,
        radius_m=site.geofence_radius,
        polygon_points=poly_pts,
        result=inside,
        notes="pre-checkin geofence test",
    )

    logger.debug("[GEOFENCE DEBUG] Result: inside=%s", inside)
    return GeofenceResponse(inside=inside, site_id=site.id, site_name=site.name)

# ===================== CHECK-IN =====================

@router.post("/check-in", response_model=MobileAttendanceResponse)
def check_in(
    worker_id: str = Form(...),
    latitude: float = Form(...),
    longitude: float = Form(...),
    embedding: str = Form(...),  # JSON string
    photo: UploadFile = File(...),
    user=Depends(require_mobile_user),
    db: Session = Depends(get_db)
):

    site_id = get_site_id_or_raise(user)

    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        raise HTTPException(400, "Invalid site")
    logger.debug("Valid site: %s", site.name)

    worker = db.query(Worker).filter(Worker.id == worker_id).first()
    if not worker:
        raise HTTPException(404, "Worker not found")
    if getattr(worker, "is_deleted", False):
        raise HTTPException(403, "Worker is deleted and cannot record attendance")
    if (getattr(worker, "status", "active") or "").lower() != "active":
        raise HTTPException(403, "Worker is inactive and cannot record attendance")

    # Store timestamps as UTC-naive values because DB columns are `timestamp without time zone`.
    # Using aware datetimes here can lead to inconsistent math when values round-trip through DB.
    utc_now = datetime.utcnow()
    local_time = utc_now.replace(tzinfo=pytz.utc).astimezone(pytz.timezone(site.timezone))

    existing = db.query(AttendanceRecord).filter(AttendanceRecord.worker_id == worker_id,AttendanceRecord.date == local_time.date()).first()

    if existing:
        raise HTTPException(400, "Already checked in today")

    # No site ownership check — site incharge can check in any worker regardless of their assigned site

    if not worker.face_embedding:
        raise HTTPException(400, "Worker face not enrolled")

    # 1️⃣ Validate image size/content and save temporarily
    temp_path = _write_validated_photo_temp(photo)

    try:
        try:
            embedding_list = json.loads(embedding)
            payload = EmbeddingPayload(embedding=embedding_list)
        except Exception:
            raise HTTPException(400, "Invalid embedding format")

        if not payload.embedding:
            raise HTTPException(400, "No face detected")

        if not is_same_person(payload.embedding, worker.face_embedding):
            similarity = cosine_similarity(payload.embedding, worker.face_embedding)
            log_face(
                event_type="check_in",
                worker_id=str(worker.id),
                worker_name=worker.full_name,
                site_id=str(site.id),
                site_name=site.name,
                similarity_score=similarity,
                threshold=float(os.getenv("THRESHOLD", 0.75)),
                result=False,
                embedding_length=len(payload.embedding),
                notes="face verification failed",
            )
            raise HTTPException(403, "Face verification failed")

        similarity = cosine_similarity(payload.embedding, worker.face_embedding)
        log_face(
            event_type="check_in",
            worker_id=str(worker.id),
            worker_name=worker.full_name,
            site_id=str(site.id),
            site_name=site.name,
            similarity_score=similarity,
            threshold=float(os.getenv("THRESHOLD", 0.75)),
            result=True,
            embedding_length=len(payload.embedding),
            notes="face verification passed",
        )
        logger.debug("Similarity score: %.4f", similarity)

        # 3️⃣ Geofence validation
        inside, distance_m, poly_pts = is_within_geofence(
            latitude, longitude,
            site.latitude, site.longitude,
            site.geofence_radius,
            boundary_type=getattr(site, "boundary_type", "circle"),
            polygon_coords=getattr(site, "polygon_coords", None),
        )
        log_geofence(
            event_type="check_in",
            worker_id=str(worker.id),
            worker_name=worker.full_name,
            site_id=str(site.id),
            site_name=site.name,
            boundary_type=site.boundary_type,
            site_lat=site.latitude,
            site_lng=site.longitude,
            worker_lat=latitude,
            worker_lng=longitude,
            distance_m=distance_m,
            radius_m=site.geofence_radius,
            polygon_points=poly_pts,
            result=inside,
        )
        if not inside:
            raise HTTPException(403, "Outside geofence")

        # Image stored under the check-in site's folder (manager's current site)
        site_folder = format_site_folder(site.name)

        # 4️⃣ Save compressed to structured folder
        permanent_path = save_compressed_attendance_image(temp_path=temp_path,site_name=site_folder,worker_id=worker.id,mode="Checkin", timezone_str=site.timezone)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)

    # 5️⃣ Create attendance record
    record = AttendanceRecord(
        worker_id=worker_id,
        check_in_site_id=site.id,
        project_id=site.project_id,
        date=local_time.date(),
        check_in_time=utc_now,
        check_in_lat=latitude,
        check_in_lng=longitude,
        check_in_selfie_url=permanent_path,
        status="checked_in",
        geofence_valid=True
    )

    db.add(record)
    db.commit()
    db.refresh(record)

    log_action(
        db=db,
        action="check_in",
        entity_type="attendance",
        entity_id=str(record.id),
        details=f"Worker {worker_id} ({worker.full_name}) checked in at site {site.name}",
        **_audit_mobile(user),
    )

    return record


# ===================== CHECK-OUT =====================

@router.post("/check-out", response_model=MobileAttendanceResponse)
def check_out(
    worker_id: str = Form(...),
    latitude: float = Form(...),
    longitude: float = Form(...),
    embedding: str = Form(...),
    photo: UploadFile = File(...),
    user=Depends(require_mobile_user),
    db: Session = Depends(get_db)
):

    site_id = get_site_id_or_raise(user)

    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        logger.warning("Check-out rejected: invalid site")
        raise HTTPException(400, "Invalid site")

    worker = db.query(Worker).filter(Worker.id == worker_id).first()
    if not worker:
        logger.warning("Check-out rejected: worker not found")
        raise HTTPException(400, "Worker not found")
    if getattr(worker, "is_deleted", False):
        raise HTTPException(403, "Worker is deleted and cannot record attendance")
    if (getattr(worker, "status", "active") or "").lower() != "active":
        raise HTTPException(403, "Worker is inactive and cannot record attendance")

    # Store timestamps as UTC-naive values because DB columns are `timestamp without time zone`.
    utc_now = datetime.utcnow()
    local_time = utc_now.replace(tzinfo=pytz.utc).astimezone(pytz.timezone(site.timezone))

    record = db.query(AttendanceRecord).filter(AttendanceRecord.worker_id == worker_id, AttendanceRecord.date == local_time.date()).first()

    if not record or not record.check_in_time:
        raise HTTPException(400, "No check-in found")

    if record.check_out_time:
        raise HTTPException(400, "Already checked out")

    # No site ownership check — a worker can check out at a different site than where they checked in

    if not worker.face_embedding:
        logger.warning("Check-out rejected: face not enrolled for worker=%s", worker_id)
        raise HTTPException(400, "Worker face not enrolled")

    temp_path = _write_validated_photo_temp(photo)

    try:
        try:
            embedding_list = json.loads(embedding)
            payload = EmbeddingPayload(embedding=embedding_list)
        except Exception:
            logger.warning("Check-out rejected: invalid embedding format for worker=%s", worker_id)
            raise HTTPException(400, "Invalid embedding format")

        if not payload.embedding:
            logger.warning("Check-out rejected: empty embedding for worker=%s", worker_id)
            raise HTTPException(400, "No face detected")

        similarity = cosine_similarity(payload.embedding, worker.face_embedding)
        logger.debug("Check-out similarity score=%.4f", similarity)

        if not is_same_person(payload.embedding, worker.face_embedding):
            log_face(
                event_type="check_out",
                worker_id=str(worker.id),
                worker_name=worker.full_name,
                site_id=str(site.id),
                site_name=site.name,
                similarity_score=similarity,
                threshold=float(os.getenv("THRESHOLD", 0.75)),
                result=False,
                embedding_length=len(payload.embedding),
                notes="face verification failed",
            )
            logger.info("Check-out face verification failed for worker=%s", worker_id)
            raise HTTPException(403, "Face verification failed")

        log_face(
            event_type="check_out",
            worker_id=str(worker.id),
            worker_name=worker.full_name,
            site_id=str(site.id),
            site_name=site.name,
            similarity_score=similarity,
            threshold=float(os.getenv("THRESHOLD", 0.75)),
            result=True,
            embedding_length=len(payload.embedding),
            notes="face verification passed",
        )

        inside, distance_m, poly_pts = is_within_geofence(
            latitude,
            longitude,
            site.latitude,
            site.longitude,
            site.geofence_radius,
            boundary_type=getattr(site, "boundary_type", "circle"),
            polygon_coords=getattr(site, "polygon_coords", None),
        )
        log_geofence(
            event_type="check_out",
            worker_id=str(worker.id),
            worker_name=worker.full_name,
            site_id=str(site.id),
            site_name=site.name,
            boundary_type=site.boundary_type,
            site_lat=site.latitude,
            site_lng=site.longitude,
            worker_lat=latitude,
            worker_lng=longitude,
            distance_m=distance_m,
            radius_m=site.geofence_radius,
            polygon_points=poly_pts,
            result=inside,
        )
        logger.debug("Check-out geofence result=%s", inside)

        if not inside:
            logger.info("Check-out rejected: outside geofence for worker=%s", worker_id)
            raise HTTPException(403, "Outside geofence")

        logger.debug("Check-out face and geofence valid for worker=%s", worker_id)

        # Image stored under the check-out site's folder (manager's current site)
        site_folder = format_site_folder(site.name)

        permanent_path = save_compressed_attendance_image(temp_path=temp_path,site_name=site_folder,worker_id=worker.id,mode="Checkout", timezone_str=site.timezone)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)

    record.check_out_site_id = site.id   # manager's current site — may differ from check-in site
    record.check_out_time = utc_now
    record.check_out_lat = latitude
    record.check_out_lng = longitude
    record.check_out_selfie_url = permanent_path
    record.status = "checked_out"
    record.geofence_valid = True

    # Calculate total hours and overtime
    try:
        if record.check_in_time and record.check_out_time:
            delta = record.check_out_time - record.check_in_time
            total_hours = math.floor(delta.total_seconds() / 3600)
        else:
            total_hours = 0
    except Exception:
        total_hours = 0

    record.total_hours = total_hours

    # compute overtime based on worker.daily_working_hours (nullable)
    dw_hours = getattr(worker, 'daily_working_hours', None) or 0
    overtime = max(0, total_hours - dw_hours)
    record.overtime_hours = overtime

    db.commit()
    db.refresh(record)

    log_action(
        db=db,
        action="check_out",
        entity_type="attendance",
        entity_id=str(record.id),
        details=f"Worker {worker_id} ({worker.full_name}) checked out at site {site.name}. Hours: {round(record.total_hours or 0, 2)}",
        **_audit_mobile(user),
    )

    return record


# --------------------------------------------------
# OFFLINE-FIRST SYNC ENDPOINTS (do not break old APK)
# --------------------------------------------------

@router.get("/sync/workers")
def mobile_sync_workers(
    updated_after: str | None = Query(None, description="ISO datetime; return workers updated after this timestamp"),
    include_embeddings: bool = Query(True),
    user=Depends(require_mobile_user),
    db: Session = Depends(get_db),
):
    """Return worker list for Room bootstrap (optionally including face_embedding).

    - Does NOT change existing /mobile/workers behavior.
    - Admin/site_incharge can fetch all active, non-deleted workers (cross-site).
    """
    q = db.query(Worker).filter(Worker.status == "active", Worker.is_deleted == False)

    if updated_after:
        try:
            dt = datetime.fromisoformat(updated_after.replace("Z", "+00:00"))
            # store updated_at as naive UTC in DB; compare using naive if tz-aware provided
            if dt.tzinfo is not None:
                dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
            q = q.filter(Worker.updated_at.isnot(None), Worker.updated_at > dt)
        except Exception:
            pass

    workers = q.order_by(Worker.full_name.asc()).all()

    def _serialize(w: Worker) -> dict:
        data = {
            "id": w.id,
            "full_name": w.full_name,
            "mobile": w.mobile,
            "status": w.status,
            "updated_at": w.updated_at.isoformat() if w.updated_at else None,
        }
        if include_embeddings:
            data["face_embedding"] = w.face_embedding
        return data

    active_ids = [
        row[0]
        for row in db.query(Worker.id)
        .filter(Worker.status == "active", Worker.is_deleted == False)
        .all()
    ]

    return {
        "count": len(workers),
        "workers": [_serialize(w) for w in workers],
        "active_worker_ids": active_ids,
    }


def _serialize_offline_attendance(
    record: AttendanceRecord,
    *,
    device_attendance_id: str | None,
    photo_stored: bool,
) -> dict:
    return {
        "persisted": True,
        "outcome": "attendance_recorded",
        "event_id": str(record.id),
        "device_attendance_id": device_attendance_id,
        "photo_stored": photo_stored,
        "local_verified": True,
        "detail": None,
        "id": record.id,
        "worker_id": record.worker_id,
        "check_in_site_id": record.check_in_site_id,
        "check_out_site_id": record.check_out_site_id,
        "project_id": record.project_id,
        "date": record.date,
        "check_in_time": record.check_in_time,
        "check_out_time": record.check_out_time,
        "status": record.status,
        "total_hours": record.total_hours,
        "overtime_hours": record.overtime_hours,
        "is_late": record.is_late,
    }


def _handle_offline_failed_attempt(
    *,
    db: Session,
    event_type: str,
    worker: Worker,
    site: Site,
    similarity_score: float | None,
    threshold: float | None,
    device_attendance_id: str | None,
    photo: UploadFile | None,
    notes: str,
) -> dict:
    if device_attendance_id:
        existing_log = (
            db.query(FaceLog)
            .filter(FaceLog.device_attendance_id == device_attendance_id)
            .first()
        )
        if existing_log:
            return {
                "persisted": True,
                "outcome": "failed_attempt_recorded",
                "event_id": str(existing_log.id),
                "device_attendance_id": device_attendance_id,
                "photo_stored": bool(existing_log.selfie_object_key),
                "local_verified": False,
                "detail": "Local verification failed (recorded)",
            }

    selfie_key = None
    if photo is not None:
        temp_path = _write_validated_photo_temp(photo)
        try:
            selfie_key = save_compressed_failed_face_image(
                temp_path=temp_path,
                site_name=format_site_folder(site.name),
                worker_id=str(worker.id),
                event_type=event_type,
                timezone_str=site.timezone,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=500,
                detail="Failed to store failed-attempt photo",
            ) from exc
        finally:
            _cleanup_temp_file(temp_path)

    try:
        face_log_id = log_face(
            event_type=event_type,
            worker_id=str(worker.id),
            worker_name=worker.full_name,
            site_id=str(site.id),
            site_name=site.name,
            similarity_score=similarity_score or 0.0,
            threshold=threshold or 0.0,
            result=False,
            embedding_length=0,
            notes=notes,
            selfie_object_key=selfie_key,
            device_attendance_id=device_attendance_id,
            raise_on_error=True,
        )
    except Exception as exc:
        _cleanup_new_r2_object(selfie_key)
        raise HTTPException(
            status_code=500,
            detail="Failed to persist failed-attempt log",
        ) from exc

    if not face_log_id:
        _cleanup_new_r2_object(selfie_key)
        raise HTTPException(
            status_code=500,
            detail="Failed to persist failed-attempt log",
        )

    return {
        "persisted": True,
        "outcome": "failed_attempt_recorded",
        "event_id": face_log_id,
        "device_attendance_id": device_attendance_id,
        "photo_stored": bool(selfie_key),
        "local_verified": False,
        "detail": "Local verification failed (recorded)",
    }


@router.post(
    "/offline/check-in",
    response_model=MobileOfflineSyncResponse,
    dependencies=[Depends(rate_limit_dependency("mobile_offline_sync", default_max=120, default_window_seconds=60))],
)
def offline_check_in(
    worker_id: str = Form(...),
    latitude: float = Form(...),
    longitude: float = Form(...),
    device_time_utc: str = Form(...),
    local_verified: bool = Form(...),
    similarity_score: float | None = Form(None),
    threshold: float | None = Form(None),
    device_attendance_id: str | None = Form(None),
    photo: UploadFile | None = File(None),
    user=Depends(require_mobile_user),
    db: Session = Depends(get_db),
):
    """Store a locally-verified check-in or persist a failed attempt explicitly.

    Rules:
    - If local_verified is False => do NOT create attendance record.
      Persist failed attempt in face_logs (+ R2 selfie if provided) and return
      an explicit persistence acknowledgement.
    - If local_verified is True => check device_attendance_id idempotency before
      logging or mutating state, validate geofence, and persist AttendanceRecord.
    """

    site_id = get_site_id_or_raise(user)
    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        raise HTTPException(400, "Invalid site")

    worker = db.query(Worker).filter(Worker.id == worker_id).first()
    if not worker:
        raise HTTPException(404, "Worker not found")

    # Strictly parse and validate device timestamp
    utc_now = _parse_and_validate_offline_timestamp(device_time_utc)

    local_time = utc_now.replace(tzinfo=pytz.utc).astimezone(pytz.timezone(site.timezone))

    # Audit local fail (no attendance record)
    if not local_verified:
        return _handle_offline_failed_attempt(
            db=db,
            event_type="offline_check_in",
            worker=worker,
            site=site,
            similarity_score=similarity_score,
            threshold=threshold,
            device_attendance_id=device_attendance_id,
            photo=photo,
            notes="local_verified=false; attendance not created",
        )

    # Idempotency check BEFORE active-worker rejection or geofence/face/audit/R2 side effects
    if device_attendance_id:
        existing_device = (
            db.query(AttendanceRecord)
            .filter(AttendanceRecord.device_attendance_id == device_attendance_id)
            .first()
        )
        if existing_device:
            return _serialize_offline_attendance(
                existing_device,
                device_attendance_id=device_attendance_id,
                photo_stored=bool(existing_device.check_in_selfie_url),
            )

    if getattr(worker, "is_deleted", False):
        raise HTTPException(403, "Worker is deleted and cannot record attendance")
    if (getattr(worker, "status", "active") or "").lower() != "active":
        raise HTTPException(403, "Worker is inactive and cannot record attendance")

    # Still validate geofence server-side
    inside, distance_m, poly_pts = is_within_geofence(
        latitude,
        longitude,
        site.latitude,
        site.longitude,
        site.geofence_radius,
        boundary_type=getattr(site, "boundary_type", "circle"),
        polygon_coords=getattr(site, "polygon_coords", None),
    )
    log_geofence(
        event_type="offline_check_in",
        worker_id=str(worker.id),
        worker_name=worker.full_name,
        site_id=str(site.id),
        site_name=site.name,
        boundary_type=site.boundary_type,
        site_lat=site.latitude,
        site_lng=site.longitude,
        worker_lat=latitude,
        worker_lng=longitude,
        distance_m=distance_m,
        radius_m=site.geofence_radius,
        polygon_points=poly_pts,
        result=inside,
        notes=f"device_attendance_id={device_attendance_id}",
        device_attendance_id=device_attendance_id,
    )
    if not inside:
        raise HTTPException(403, "Outside geofence")

    # Prevent duplicate check-in for the same local date
    existing = db.query(AttendanceRecord).filter(
        AttendanceRecord.worker_id == worker_id,
        AttendanceRecord.date == local_time.date(),
    ).first()
    if existing:
        raise HTTPException(400, "Already checked in today")

    # Face pass audit log (optional)
    log_face(
        event_type="offline_check_in",
        worker_id=str(worker.id),
        worker_name=worker.full_name,
        site_id=str(site.id),
        site_name=site.name,
        similarity_score=float(similarity_score) if similarity_score is not None else 0.0,
        threshold=float(threshold) if threshold is not None else float(os.getenv("THRESHOLD", 0.75)),
        result=True,
        embedding_length=0,
        notes=f"device_local_verification_passed device_attendance_id={device_attendance_id}",
        device_attendance_id=device_attendance_id,
    )

    selfie_key = None
    if photo is not None:
        temp_path = _write_validated_photo_temp(photo)
        site_folder = format_site_folder(site.name)
        try:
            selfie_key = save_compressed_attendance_image(
                temp_path=temp_path,
                site_name=site_folder,
                worker_id=worker.id,
                mode="Checkin",
                timezone_str=site.timezone,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=500,
                detail="Failed to store check-in photo",
            ) from exc
        finally:
            _cleanup_temp_file(temp_path)

    record = AttendanceRecord(
        worker_id=worker_id,
        check_in_site_id=site.id,
        project_id=site.project_id,
        date=local_time.date(),
        check_in_time=utc_now,
        check_in_lat=latitude,
        check_in_lng=longitude,
        check_in_selfie_url=selfie_key,
        device_attendance_id=device_attendance_id or None,
        status="checked_in",
        geofence_valid=True,
    )

    db.add(record)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        _cleanup_new_r2_object(selfie_key)
        if device_attendance_id:
            existing_device = (
                db.query(AttendanceRecord)
                .filter(AttendanceRecord.device_attendance_id == device_attendance_id)
                .first()
            )
            if existing_device:
                return _serialize_offline_attendance(
                    existing_device,
                    device_attendance_id=device_attendance_id,
                    photo_stored=bool(existing_device.check_in_selfie_url),
                )
        raise HTTPException(status_code=500, detail="Failed to persist offline check-in") from exc
    except Exception as exc:
        db.rollback()
        _cleanup_new_r2_object(selfie_key)
        raise HTTPException(status_code=500, detail="Failed to persist offline check-in") from exc
    db.refresh(record)

    log_action(
        db=db,
        action="offline_check_in",
        entity_type="attendance",
        entity_id=str(record.id),
        details=f"Offline check-in stored worker={worker.id} site={site.name} device_attendance_id={device_attendance_id}",
        **_audit_mobile(user),
    )

    return _serialize_offline_attendance(
        record,
        device_attendance_id=device_attendance_id,
        photo_stored=bool(record.check_in_selfie_url),
    )


@router.post(
    "/offline/check-out",
    response_model=MobileOfflineSyncResponse,
    dependencies=[Depends(rate_limit_dependency("mobile_offline_sync", default_max=120, default_window_seconds=60))],
)
def offline_check_out(
    worker_id: str = Form(...),
    latitude: float = Form(...),
    longitude: float = Form(...),
    device_time_utc: str = Form(...),
    local_verified: bool = Form(...),
    similarity_score: float | None = Form(None),
    threshold: float | None = Form(None),
    device_attendance_id: str | None = Form(None),
    photo: UploadFile | None = File(None),
    user=Depends(require_mobile_user),
    db: Session = Depends(get_db),
):
    """Store a locally-verified check-out or persist a failed attempt explicitly."""

    site_id = get_site_id_or_raise(user)
    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        raise HTTPException(400, "Invalid site")

    worker = db.query(Worker).filter(Worker.id == worker_id).first()
    if not worker:
        raise HTTPException(404, "Worker not found")

    utc_now = _parse_and_validate_offline_timestamp(device_time_utc)

    local_time = utc_now.replace(tzinfo=pytz.utc).astimezone(pytz.timezone(site.timezone))

    if not local_verified:
        return _handle_offline_failed_attempt(
            db=db,
            event_type="offline_check_out",
            worker=worker,
            site=site,
            similarity_score=similarity_score,
            threshold=threshold,
            device_attendance_id=device_attendance_id,
            photo=photo,
            notes="local_verified=false; attendance not updated",
        )

    # Idempotency check BEFORE active-worker rejection, duplicate-checkout rejection or logging side effects
    if device_attendance_id:
        existing_checkout = (
            db.query(AttendanceRecord)
            .filter(AttendanceRecord.check_out_device_attendance_id == device_attendance_id)
            .first()
        )
        if existing_checkout:
            return _serialize_offline_attendance(
                existing_checkout,
                device_attendance_id=device_attendance_id,
                photo_stored=bool(existing_checkout.check_out_selfie_url),
            )

    if getattr(worker, "is_deleted", False):
        raise HTTPException(403, "Worker is deleted and cannot record attendance")
    if (getattr(worker, "status", "active") or "").lower() != "active":
        raise HTTPException(403, "Worker is inactive and cannot record attendance")

    record = db.query(AttendanceRecord).filter(AttendanceRecord.worker_id == worker_id,AttendanceRecord.date == local_time.date(),).first()

    if not record or not record.check_in_time:
        raise HTTPException(400, "No check-in found")

    if record.check_out_time:
        raise HTTPException(400, "Already checked out")

    # Validate geofence server-side for offline check-out
    inside, distance_m, poly_pts = is_within_geofence(
        latitude,
        longitude,
        site.latitude,
        site.longitude,
        site.geofence_radius,
        boundary_type=getattr(site, "boundary_type", "circle"),
        polygon_coords=getattr(site, "polygon_coords", None),
    )
    log_geofence(
        event_type="offline_check_out",
        worker_id=str(worker.id),
        worker_name=worker.full_name,
        site_id=str(site.id),
        site_name=site.name,
        boundary_type=site.boundary_type,
        site_lat=site.latitude,
        site_lng=site.longitude,
        worker_lat=latitude,
        worker_lng=longitude,
        distance_m=distance_m,
        radius_m=site.geofence_radius,
        polygon_points=poly_pts,
        result=inside,
        notes=f"device_attendance_id={device_attendance_id}",
        device_attendance_id=device_attendance_id,
    )
    if not inside:
        raise HTTPException(status_code=403, detail="Outside geofence")

    log_face(
        event_type="offline_check_out",
        worker_id=str(worker.id),
        worker_name=worker.full_name,
        site_id=str(site.id),
        site_name=site.name,
        similarity_score=float(similarity_score) if similarity_score is not None else 0.0,
        threshold=float(threshold) if threshold is not None else float(os.getenv("THRESHOLD", 0.75)),
        result=True,
        embedding_length=0,
        notes=f"device_local_verification_passed device_attendance_id={device_attendance_id}",
        device_attendance_id=device_attendance_id,
    )

    selfie_key = None
    if photo is not None:
        temp_path = _write_validated_photo_temp(photo)
        site_folder = format_site_folder(site.name)
        try:
            selfie_key = save_compressed_attendance_image(
                temp_path=temp_path,
                site_name=site_folder,
                worker_id=worker.id,
                mode="Checkout",
                timezone_str=site.timezone,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=500,
                detail="Failed to store check-out photo",
            ) from exc
        finally:
            _cleanup_temp_file(temp_path)

    record.check_out_site_id = site.id
    record.check_out_time = utc_now
    record.check_out_lat = latitude
    record.check_out_lng = longitude
    record.check_out_device_attendance_id = device_attendance_id or None
    if selfie_key:
        record.check_out_selfie_url = selfie_key
    record.status = "checked_out"
    record.geofence_valid = True

    try:
        if record.check_in_time and record.check_out_time:
            delta = record.check_out_time - record.check_in_time
            total_hours = math.floor(delta.total_seconds() / 3600)
        else:
            total_hours = 0
    except Exception:
        total_hours = 0

    record.total_hours = total_hours

    dw_hours = getattr(worker, "daily_working_hours", None) or 0
    record.overtime_hours = max(0, total_hours - dw_hours)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        _cleanup_new_r2_object(selfie_key)
        if device_attendance_id:
            existing_checkout = (
                db.query(AttendanceRecord)
                .filter(AttendanceRecord.check_out_device_attendance_id == device_attendance_id)
                .first()
            )
            if existing_checkout:
                return _serialize_offline_attendance(
                    existing_checkout,
                    device_attendance_id=device_attendance_id,
                    photo_stored=bool(existing_checkout.check_out_selfie_url),
                )
        raise HTTPException(status_code=500, detail="Failed to persist offline check-out") from exc
    except Exception as exc:
        db.rollback()
        _cleanup_new_r2_object(selfie_key)
        raise HTTPException(status_code=500, detail="Failed to persist offline check-out") from exc
    db.refresh(record)

    log_action(
        db=db,
        action="offline_check_out",
        entity_type="attendance",
        entity_id=str(record.id),
        details=f"Offline check-out stored worker={worker.id} site={site.name} device_attendance_id={device_attendance_id}",
        **_audit_mobile(user),
    )

    return _serialize_offline_attendance(
        record,
        device_attendance_id=device_attendance_id,
        photo_stored=bool(record.check_out_selfie_url),
    )


@router.post("/offline/selfie")
def offline_upload_selfie(
    attendance_id: str = Form(..., description="Server attendance id (UUID)"),
    mode: str = Form(..., description="Checkin|Checkout"),
    photo: UploadFile = File(...),
    user=Depends(require_mobile_user),
    db: Session = Depends(get_db),
):
    """Upload selfie later for an already-created attendance record."""

    site_id = get_site_id_or_raise(user)
    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        raise HTTPException(400, "Invalid site")

    mode_normalized = (mode or "").strip().lower()
    if mode_normalized not in {"checkin", "checkout"}:
        raise HTTPException(400, "Invalid mode. Must be Checkin or Checkout")

    try:
        _UUID(attendance_id)
    except (ValueError, TypeError):
        raise HTTPException(400, "Invalid attendance_id format")

    record = db.query(AttendanceRecord).filter(AttendanceRecord.id == attendance_id).first()
    if not record:
        raise HTTPException(404, "Attendance not found")

    if mode_normalized == "checkin":
        if str(record.check_in_site_id) != str(site.id):
            raise HTTPException(403, "Not authorized to update selfie for this attendance record")
    else:
        if record.check_out_site_id is None or str(record.check_out_site_id) != str(site.id):
            raise HTTPException(403, "Not authorized to update selfie for this attendance record")

    raw_bytes = read_limited_upload_sync(photo)
    validated = validate_image_bytes(raw_bytes, declared_content_type=photo.content_type)

    # Store under current site's folder (manager current site)
    site_folder = format_site_folder(site.name)
    temp_path = f"/tmp/{uuid.uuid4()}{validated.extension}"
    object_key = None

    try:
        with open(temp_path, "wb") as buffer:
            buffer.write(validated.file_bytes)

        object_key = save_compressed_attendance_image(
            temp_path=temp_path,
            site_name=site_folder,
            worker_id=record.worker_id,
            mode="Checkin" if mode_normalized == "checkin" else "Checkout",
            timezone_str=site.timezone,
        )

        if mode_normalized == "checkin":
            record.check_in_selfie_url = object_key
        else:
            record.check_out_selfie_url = object_key

        try:
            db.commit()
        except Exception as exc:
            db.rollback()
            if object_key:
                try:
                    s3.delete_object(Bucket=R2_BUCKET, Key=object_key)
                except Exception:
                    pass
            raise HTTPException(500, "Failed to persist selfie reference") from exc
    finally:
        try:
            if os.path.exists(temp_path):
                os.remove(temp_path)
        except Exception:
            pass

    return {"message": "Selfie uploaded", "object_key": object_key}


# --------------------------------------------------
# GEOFENCE SYNC ENDPOINT (for offline caching)
# --------------------------------------------------
@router.get("/sync/site")
def sync_site(user=Depends(require_mobile_user), db: Session = Depends(get_db)):
    site_id = get_site_id_or_raise(user)

    site = db.query(Site).filter(Site.id == site_id, Site.is_deleted == False).first()
    if not site:
        raise HTTPException(status_code=404, detail="Site not found")

    return {
        "site": {
            "id": str(site.id),
            "name": site.name,
            "boundary_type": getattr(site, "boundary_type", "circle"),
            "latitude": site.latitude,
            "longitude": site.longitude,
            "geofence_radius": site.geofence_radius,
            "polygon_coords": getattr(site, "polygon_coords", None),
            "timezone": site.timezone,
            "updated_at": site.updated_at.isoformat() if getattr(site, "updated_at", None) else None,
        }
    }






