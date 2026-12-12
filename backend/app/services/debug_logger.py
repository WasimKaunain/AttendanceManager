"""
DB-backed debug loggers for face verification and geofence checks.
Writes to:  geofence_logs  and  face_logs  tables in PostgreSQL.
These persist across Render restarts and redeploys.
"""

import logging
from sqlalchemy.exc import IntegrityError
from app.db.session import SessionLocal
from app.models.debug_log import GeofenceLog, FaceLog

logger = logging.getLogger(__name__)


def log_face(
    event_type: str,
    worker_id: str,
    worker_name: str,
    site_id: str,
    site_name: str,
    similarity_score: float,
    threshold: float,
    result: bool,
    embedding_length: int = 0,
    notes: str = "",
    selfie_object_key: str | None = None,
    device_attendance_id: str | None = None,
    raise_on_error: bool = False,
) -> str | None:
    """Insert one row into face_logs (idempotent when device_attendance_id is provided)."""
    db = SessionLocal()
    try:
        entry = FaceLog(
            event_type=event_type,
            worker_id=worker_id,
            worker_name=worker_name,
            site_id=site_id,
            site_name=site_name,
            similarity_score=similarity_score,
            threshold=threshold,
            result=result,
            embedding_length=embedding_length,
            selfie_object_key=selfie_object_key,
            device_attendance_id=device_attendance_id or None,
            notes=notes,
        )
        db.add(entry)
        db.commit()
        db.refresh(entry)
        return str(entry.id)
    except IntegrityError:
        db.rollback()
        if device_attendance_id:
            existing = (
                db.query(FaceLog)
                .filter(FaceLog.device_attendance_id == device_attendance_id)
                .first()
            )
            if existing:
                return str(existing.id)
        if raise_on_error:
            raise
        return None
    except Exception as e:
        db.rollback()
        logger.warning("face_log write failed: %s", e)
        if raise_on_error:
            raise
        return None
    finally:
        db.close()


def log_geofence(
    event_type: str,
    worker_id: str,
    worker_name: str,
    site_id: str,
    site_name: str,
    boundary_type: str,
    site_lat: float,
    site_lng: float,
    worker_lat: float,
    worker_lng: float,
    distance_m: float,
    radius_m: float,
    polygon_points: int,
    result: bool,
    notes: str = "",
    device_attendance_id: str | None = None,
    raise_on_error: bool = False,
) -> str | None:
    """Insert one row into geofence_logs (idempotent when device_attendance_id is provided)."""
    db = SessionLocal()
    try:
        entry = GeofenceLog(
            event_type=event_type,
            worker_id=worker_id,
            worker_name=worker_name,
            site_id=site_id,
            site_name=site_name,
            boundary_type=boundary_type or "circle",
            site_lat=site_lat,
            site_lng=site_lng,
            worker_lat=worker_lat,
            worker_lng=worker_lng,
            distance_m=distance_m,
            radius_m=radius_m,
            polygon_points=polygon_points,
            result=result,
            device_attendance_id=device_attendance_id or None,
            notes=notes,
        )
        db.add(entry)
        db.commit()
        db.refresh(entry)
        return str(entry.id)
    except IntegrityError:
        db.rollback()
        if device_attendance_id:
            existing = (
                db.query(GeofenceLog)
                .filter(GeofenceLog.device_attendance_id == device_attendance_id)
                .first()
            )
            if existing:
                return str(existing.id)
        if raise_on_error:
            raise
        return None
    except Exception as e:
        db.rollback()
        logger.warning("geofence_log write failed: %s", e)
        if raise_on_error:
            raise
        return None
    finally:
        db.close()
