"""Image intake: validation, normalisation and cheap deterministic checks that
do not need a model."""
from __future__ import annotations

import base64
import hashlib
import io

from PIL import ExifTags, Image, ImageOps, ImageStat, UnidentifiedImageError

Image.MAX_IMAGE_PIXELS = 60_000_000  # refuse decompression bombs
MAX_SIDE = 1568
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "MPO"}
_EDITORS = ("photoshop", "gimp", "lightroom", "snapseed", "picsart", "canva", "pixelmator", "affinity")


class ImageRejected(ValueError):
    """Raised with a message that is safe to show the user."""


def prepare(raw: bytes, max_bytes: int) -> dict:
    if not raw:
        raise ImageRejected("The file is empty.")
    if len(raw) > max_bytes:
        raise ImageRejected(f"Image is larger than {max_bytes // (1024 * 1024)} MB.")
    try:
        img = Image.open(io.BytesIO(raw))
        fmt = img.format
        img.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ImageRejected("That file is not a readable image (JPEG, PNG or WebP).") from exc
    if fmt not in ALLOWED_FORMATS:
        raise ImageRejected(f"Unsupported image format: {fmt}. Use JPEG, PNG or WebP.")

    provenance = _provenance(img)
    img = ImageOps.exif_transpose(img)  # phone photos: apply rotation so boxes line up
    img = img.convert("RGB")
    width, height = img.size

    checks: list[str] = []
    if min(width, height) < 480:
        checks.append("low_resolution")
    brightness = ImageStat.Stat(img.convert("L")).mean[0]
    if brightness < 35:
        checks.append("too_dark")
    elif brightness > 235:
        checks.append("overexposed")

    if max(img.size) > MAX_SIDE:
        img.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "data_url": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(),
        "width": width,
        "height": height,
        "bytes": len(raw),
        "precheck_issues": checks,
        "provenance": provenance,
    }


def _provenance(img: Image.Image) -> dict:
    """Signals only, never a verdict. Messaging apps and screenshots strip EXIF,
    so a missing capture date is common on honest photos."""
    out = {"has_exif": False, "captured_at": None, "device": None, "editing_software": None}
    try:
        exif = img.getexif()
    except Exception:
        return out
    if not exif:
        return out
    out["has_exif"] = True
    tags = {ExifTags.TAGS.get(k, k): v for k, v in exif.items()}
    try:
        tags.update({ExifTags.TAGS.get(k, k): v for k, v in exif.get_ifd(ExifTags.IFD.Exif).items()})
    except Exception:
        pass
    out["captured_at"] = str(tags.get("DateTimeOriginal") or tags.get("DateTime") or "") or None
    device = " ".join(str(tags.get(k, "")).strip() for k in ("Make", "Model")).strip()
    out["device"] = device or None
    software = str(tags.get("Software", "")).strip()
    if software and any(e in software.lower() for e in _EDITORS):
        out["editing_software"] = software
    return out
