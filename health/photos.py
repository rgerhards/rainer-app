import base64
import json
import re
from datetime import UTC, timedelta
from decimal import Decimal
from io import BytesIO
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.dateparse import parse_datetime
from django.views.decorators.debug import sensitive_variables
from PIL import Image, ImageOps

from accounts.models import Account
from core.images import render_jpeg

from .google import data_cipher
from .models import ScalePhoto

MAX_BYTES = 2 * 1024 * 1024
MAX_JSON_BYTES = 4 * ((MAX_BYTES + 2) // 3) + 4096
MAX_PIXELS = 20_000_000
STANDARD_DAYS = 3
DIAGNOSTIC_DAYS = 30
INCOMPLETE_REASON = "Erkennung nicht abgeschlossen."


def _weight(value):
    if value == "":
        return ""
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,3}(?:[.,][0-9]{1,3})?", value):
        raise ValueError
    number = Decimal(value.replace(",", "."))
    if number <= 0:
        raise ValueError
    return format(number.normalize(), "f")


@sensitive_variables()
def decode_photo(data):
    if not isinstance(data, dict) or set(data) != {
        "client_id", "measured_at", "photo", "detected", "confirmed", "crop", "version", "reason",
    } or data["version"] != "2":
        raise ValueError
    at = parse_datetime(data["measured_at"])
    if at is None or timezone.is_naive(at) or not 1900 <= at.year <= 9998:
        raise ValueError
    client_id = UUID(data["client_id"])
    reason = data["reason"]
    if not isinstance(reason, str) or len(reason) > 160 or any(ord(char) < 32 for char in reason):
        raise ValueError
    detected, confirmed = _weight(data["detected"]), _weight(data["confirmed"])
    raw = base64.b64decode(data["photo"], validate=True)
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError
    crop = data["crop"]
    with Image.open(BytesIO(raw), formats=("JPEG",)) as original:
        if original.width * original.height > MAX_PIXELS:
            raise ValueError
        image = ImageOps.exif_transpose(original)
        crop_jpeg = None
        if crop is not None:
            if not isinstance(crop, list) or len(crop) != 4 or any(type(value) is not int for value in crop):
                raise ValueError
            x, y, width, height = crop
            if min(x, y) < 0 or min(width, height) <= 0 or x + width > image.width or y + height > image.height:
                raise ValueError
            crop_jpeg = render_jpeg(
                image.crop((x, y, x + width, y + height)), max_edge=1200, max_bytes=MAX_BYTES,
            )
        jpeg = render_jpeg(image, max_edge=1600, max_bytes=MAX_BYTES)
    metadata = {
        "measured_at": at.astimezone(UTC).isoformat(),
        "detected": detected,
        "confirmed": confirmed,
        "reason": reason,
        "version": data["version"],
        "crop": json.dumps(crop),
        "source": salted_hmac("health.scale-photo", raw, algorithm="sha256").hexdigest(),
    }
    return client_id, at, metadata, jpeg, crop_jpeg


@sensitive_variables()
@transaction.atomic
def store(owner, client_id, measured_at, metadata, jpeg, crop_jpeg, *, device=None):
    if device is None:
        account = Account.objects.select_for_update(of=("self",)).filter(
            user=owner, user__is_active=True, emergency=False,
        ).only("user_id", "module_keys").first()
    else:
        from lunch.mobile import _lock_device_account

        account = _lock_device_account(device)
    if account is None or account.user_id != owner.pk or "health" not in account.module_keys:
        raise ValidationError("Zugriff widerrufen.", code="unauthorized")

    now = timezone.now()
    photo = ScalePhoto.objects.select_for_update().filter(owner=owner, client_id=client_id).first()
    first_reason = metadata["reason"]
    earlier_failure = False
    attempts = []
    fingerprint = salted_hmac(
        "health.scale-photo.attempt", json.dumps(metadata, sort_keys=True), algorithm="sha256",
    ).hexdigest()
    if photo is not None:
        if photo.expires_at is None or (not photo.pinned and photo.expires_at <= now):
            raise ValidationError("Foto ist nicht mehr verfügbar.", code="conflict")
        previous = photo.get_details()
        if any(previous[key] != metadata[key] for key in ("measured_at", "source", "version")):
            raise ValidationError("Foto-ID wurde bereits verwendet.", code="conflict")
        attempts = json.loads(previous["attempts"])
        if fingerprint in attempts:
            return
        if previous["confirmed"] or len(attempts) >= 100:
            raise ValidationError("Foto-ID wurde bereits verwendet.", code="conflict")
        previous_reason = previous["initial_reason"]
        first_reason = metadata["reason"] if previous_reason in {"", INCOMPLETE_REASON} else previous_reason
        earlier_failure = previous["earlier_failure"] == "1" or (
            previous["reason"] != INCOMPLETE_REASON
            and (not previous["detected"] or previous["detected"] != metadata["detected"])
        )
    else:
        photo = ScalePhoto(owner=owner, client_id=client_id)
    base = min(measured_at, photo.created_at or now)
    diagnostic = earlier_failure or not metadata["confirmed"] or metadata["confirmed"] != metadata["detected"]
    expires_at = base + timedelta(days=DIAGNOSTIC_DAYS if diagnostic else STANDARD_DAYS)
    if expires_at <= now and not photo.pinned:
        raise ValidationError("Foto ist bereits abgelaufen.", code="conflict")
    photo.expires_at = expires_at
    photo.set_details({
        **metadata,
        "initial_reason": first_reason,
        "earlier_failure": "1" if earlier_failure else "0",
        "attempts": json.dumps([*attempts, fingerprint]),
    })
    cipher = data_cipher()
    if photo._state.adding:
        photo.encrypted_photo = cipher.encrypt(jpeg)
    photo.encrypted_crop = cipher.encrypt(crop_jpeg) if crop_jpeg is not None else None
    photo.save()


def available(owner, *, now=None):
    return ScalePhoto.objects.filter(owner=owner, expires_at__isnull=False).filter(
        Q(pinned=True) | Q(expires_at__gt=now or timezone.now()),
    )


def cleanup(now, *, apply=False):
    expired = ScalePhoto.objects.filter(pinned=False, expires_at__lte=now)
    if not apply:
        return expired.count()
    # Keep only the owner and identifier so delayed client retries cannot restore deleted photos.
    return expired.update(encrypted_payload=b"", encrypted_photo=None, encrypted_crop=None, expires_at=None)
