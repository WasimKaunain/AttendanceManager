import io
import os
import re
import uuid
import warnings
from dataclasses import dataclass

from fastapi import HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError

DEFAULT_MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB
# Hard cap matches Nginx client_max_body_size (25m) to prevent misconfiguration OOMs.
HARD_MAX_UPLOAD_BYTES = 25 * 1024 * 1024

DEFAULT_MAX_IMAGE_WIDTH = 4096
DEFAULT_MAX_IMAGE_HEIGHT = 4096
DEFAULT_MAX_IMAGE_PIXELS = 16_000_000  # 16 MP

ALLOWED_IMAGE_FORMATS: dict[str, tuple[str, str]] = {
    "JPEG": ("image/jpeg", ".jpg"),
    "PNG": ("image/png", ".png"),
    "WEBP": ("image/webp", ".webp"),
}


@dataclass(frozen=True)
class ValidatedImageUpload:
    file_bytes: bytes
    content_type: str
    extension: str
    image_format: str
    width: int
    height: int


def get_max_upload_bytes() -> int:
    raw = os.getenv("MAX_UPLOAD_BYTES", "").strip()
    if raw:
        try:
            value = int(raw)
            if value > 0:
                return min(value, HARD_MAX_UPLOAD_BYTES)
        except ValueError:
            pass
    raw_mb = os.getenv("MAX_UPLOAD_SIZE_MB", "").strip()
    if raw_mb:
        try:
            value = int(raw_mb)
            if value > 0:
                return min(value * 1024 * 1024, HARD_MAX_UPLOAD_BYTES)
        except ValueError:
            pass
    return DEFAULT_MAX_UPLOAD_BYTES


def _get_positive_int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if raw:
        try:
            value = int(raw)
            if value > 0:
                return value
        except ValueError:
            pass
    return default


def read_limited_upload_sync(upload: UploadFile, max_bytes: int | None = None) -> bytes:
    limit = max_bytes if max_bytes is not None else get_max_upload_bytes()
    chunks: list[bytes] = []
    total = 0
    chunk_size = 64 * 1024
    upload.file.seek(0)
    while True:
        chunk = upload.file.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise HTTPException(
                status_code=413,
                detail=f"Uploaded file exceeds maximum allowed size of {limit} bytes",
            )
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    return data


async def read_limited_upload_async(upload: UploadFile, max_bytes: int | None = None) -> bytes:
    limit = max_bytes if max_bytes is not None else get_max_upload_bytes()
    chunks: list[bytes] = []
    total = 0
    chunk_size = 64 * 1024
    await upload.seek(0)
    while True:
        chunk = await upload.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise HTTPException(
                status_code=413,
                detail=f"Uploaded file exceeds maximum allowed size of {limit} bytes",
            )
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    return data


def _normalize_mime(mime: str | None) -> str | None:
    if not mime:
        return None
    cleaned = mime.split(";", 1)[0].strip().lower()
    if not cleaned:
        return None
    if cleaned == "image/jpg":
        return "image/jpeg"
    return cleaned


def validate_image_bytes(
    file_bytes: bytes,
    declared_content_type: str | None = None,
) -> ValidatedImageUpload:
    """Validate actual image bytes, dimensions, pixel count, and full decodability."""
    max_width = _get_positive_int_env("MAX_IMAGE_WIDTH", DEFAULT_MAX_IMAGE_WIDTH)
    max_height = _get_positive_int_env("MAX_IMAGE_HEIGHT", DEFAULT_MAX_IMAGE_HEIGHT)
    max_pixels = _get_positive_int_env("MAX_IMAGE_PIXELS", DEFAULT_MAX_IMAGE_PIXELS)

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(file_bytes)) as img:
                fmt = (img.format or "").upper()
                width, height = img.size
                if fmt not in ALLOWED_IMAGE_FORMATS:
                    raise HTTPException(
                        status_code=415,
                        detail="Unsupported image type. Allowed types: JPEG, PNG, WEBP",
                    )
                if width <= 0 or height <= 0 or width > max_width or height > max_height or (width * height) > max_pixels:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Image dimensions exceed maximum allowed limits ({max_width}x{max_height}, {max_pixels} pixels)",
                    )
                img.verify()

            # Reopen and fully decode pixel stream to catch truncated/corrupted files
            with Image.open(io.BytesIO(file_bytes)) as decoded:
                decoded.load()
    except HTTPException:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise HTTPException(
            status_code=413,
            detail="Image exceeds safe pixel decompression limits",
        ) from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid, truncated, or corrupted image file",
        ) from exc

    content_type, extension = ALLOWED_IMAGE_FORMATS[fmt]
    normalized_declared = _normalize_mime(declared_content_type)
    if (
        normalized_declared
        and normalized_declared != "application/octet-stream"
        and normalized_declared != content_type
    ):
        raise HTTPException(
            status_code=415,
            detail=f"Declared Content-Type '{normalized_declared}' does not match detected image format '{fmt}'",
        )

    return ValidatedImageUpload(
        file_bytes=file_bytes,
        content_type=content_type,
        extension=extension,
        image_format=fmt,
        width=width,
        height=height,
    )


def generate_safe_asset_filename(original_filename: str | None, extension: str) -> str:
    stem = (original_filename or "asset").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    stem = stem.rsplit(".", 1)[0]
    safe_stem = re.sub(r"[^a-zA-Z0-9_-]", "_", stem).strip("_")[:40] or "asset"
    return f"{safe_stem}_{uuid.uuid4().hex[:12]}{extension}"
