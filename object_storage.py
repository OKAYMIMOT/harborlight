"""Tenant-isolated media object storage (S3/R2 with local disk fallback).

Stores pantry receipt photos and branding logos outside database rows using
strict per-tenant key prefixes: ``org_{org_id}/{category}/{uuid}.{ext}``.
"""
from __future__ import annotations

import base64
import os
import re
import uuid
from pathlib import Path
from typing import Tuple

MEDIA_ROOT = Path(os.getenv("HARBORLIGHT_MEDIA_DIR", "data/tenant_media")).resolve()
S3_MEDIA_BUCKET = os.getenv("S3_MEDIA_BUCKET", "").strip()
S3_ENDPOINT_URL = os.getenv("S3_ENDPOINT_URL", "").strip() or None
AWS_REGION = os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION", "us-west-2")).strip()

_DATA_URL_RE = re.compile(r"^data:(image/(?:jpeg|jpg|png|webp));base64,([A-Za-z0-9+/=\s]+)$", re.IGNORECASE)
_EXT_BY_MIME = {
    "image/jpeg": ("jpg", "image/jpeg"),
    "image/jpg": ("jpg", "image/jpeg"),
    "image/png": ("png", "image/png"),
    "image/webp": ("webp", "image/webp"),
}
_MIME_BY_EXT = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
MAX_MEDIA_BYTES = 5 * 1024 * 1024  # 5 MB


def _active_s3_bucket() -> str:
    return os.getenv("S3_MEDIA_BUCKET", "").strip() or S3_MEDIA_BUCKET


def get_media_storage_status() -> dict:
    """Report whether tenant receipt/branding media uses durable S3 or ephemeral local container disk."""
    bucket = _active_s3_bucket()
    app_env = os.getenv("APP_ENV", "development").strip().lower()
    durable = bool(bucket)
    warning = (
        "S3_MEDIA_BUCKET is not configured in production; uploaded receipt photos are stored on ephemeral container disk and will be lost on redeploy."
        if (app_env in ("production", "prod", "staging") and not durable)
        else ""
    )
    return {
        "mode": "s3" if durable else "ephemeral_local_disk",
        "bucket_configured": durable,
        "durable": durable,
        "warning": warning,
    }


def _s3_client():
    bucket = _active_s3_bucket()
    if not bucket:
        return None
    try:
        import boto3  # type: ignore

        kwargs = {"region_name": AWS_REGION}
        if S3_ENDPOINT_URL:
            kwargs["endpoint_url"] = S3_ENDPOINT_URL
        return boto3.client("s3", **kwargs)
    except Exception:
        return None


def _validate_image_magic_bytes(mime_in: str, blob: bytes) -> None:
    """Verify actual binary file headers match declared image MIME and reject HTML/SVG/script polyglots."""
    if len(blob) < 12:
        raise ValueError("Media file is too small or corrupted.")
    head_lower = blob[:512].lower()
    for bad_sig in (b"<script", b"<svg", b"<!doctype html", b"<html", b"javascript:", b"<?php"):
        if bad_sig in head_lower:
            raise ValueError("Malicious or active script content detected in upload.")
    if mime_in in ("image/jpeg", "image/jpg"):
        if not blob.startswith(b"\xff\xd8\xff"):
            raise ValueError("File content does not match JPEG magic bytes.")
    elif mime_in == "image/png":
        if not blob.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("File content does not match PNG magic bytes.")
    elif mime_in == "image/webp":
        if not (blob[:4] == b"RIFF" and blob[8:12] == b"WEBP"):
            raise ValueError("File content does not match WebP magic bytes.")
    else:
        raise ValueError("Unsupported media type.")


def store_tenant_media(org_id: int, category: str, data_url: str) -> str:
    """Persist a base64 image data URL to S3 or tenant-scoped local disk and return its API URL.

    If ``data_url`` is already an ``/api/media/org_{org_id}/...`` URL, returns it unchanged.
    """
    raw = str(data_url or "").strip()
    if not raw:
        return ""
    if raw.startswith(f"/api/media/org_{int(org_id)}/") or raw.startswith(f"/api/public/media/org_{int(org_id)}/"):
        return raw
    m = _DATA_URL_RE.match(raw)
    if not m:
        raise ValueError("Media must be a valid JPEG, PNG, or WebP base64 data URL.")
    mime_in = m.group(1).lower()
    ext, content_type = _EXT_BY_MIME[mime_in]
    blob = base64.b64decode(m.group(2))
    if len(blob) > MAX_MEDIA_BYTES:
        raise ValueError("Media file exceeds 5 MB limit.")
    _validate_image_magic_bytes(mime_in, blob)
    safe_cat = re.sub(r"[^a-z0-9_-]+", "", category.lower()) or "misc"
    key = f"org_{int(org_id)}/{safe_cat}/{uuid.uuid4().hex}.{ext}"

    s3 = _s3_client()
    if s3 is not None:
        s3.put_object(
            Bucket=_active_s3_bucket(),
            Key=key,
            Body=blob,
            ContentType=content_type,
            ServerSideEncryption="AES256",
        )
    else:
        target = (MEDIA_ROOT / key).resolve()
        if not str(target).startswith(str(MEDIA_ROOT)):
            raise PermissionError("Invalid media path.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)

    if safe_cat == "branding":
        return f"/api/public/media/{key}"
    return f"/api/media/{key}"


def load_tenant_media(org_id: int, media_key: str, *, branding_only: bool = False) -> Tuple[bytes, str]:
    """Load a tenant-scoped media file, strictly enforcing that ``media_key`` belongs to ``org_id``."""
    clean_key = str(media_key or "").lstrip("/")
    if ".." in clean_key or "\\" in clean_key:
        raise PermissionError("Invalid media key.")
    expected_prefix = f"org_{int(org_id)}/branding/" if branding_only else f"org_{int(org_id)}/"
    if not clean_key.startswith(expected_prefix):
        raise PermissionError("Cross-tenant media access denied.")

    s3 = _s3_client()
    if s3 is not None:
        obj = s3.get_object(Bucket=_active_s3_bucket(), Key=clean_key)
        data = obj["Body"].read()
        ctype = obj.get("ContentType") or _MIME_BY_EXT.get(Path(clean_key).suffix.lower(), "application/octet-stream")
        return data, ctype

    target = (MEDIA_ROOT / clean_key).resolve()
    if not str(target).startswith(str(MEDIA_ROOT)) or not target.is_file():
        raise FileNotFoundError("Media file not found.")
    ctype = _MIME_BY_EXT.get(target.suffix.lower(), "application/octet-stream")
    return target.read_bytes(), ctype
