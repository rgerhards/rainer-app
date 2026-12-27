"""Paired Android endpoints for recognizing and saving a water-meter reading."""
import json
import logging
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid4

from django.core import signing
from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, transaction
from django.http import JsonResponse, UnreadablePostError
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import Reading, WaterMeter, WaterPhoto
from .reference import latest_reading, previous_label


MAX_PHOTO_BYTES = 2 * 1024 * 1024
MAX_CAPTURE_BYTES = 8 * 1024 * 1024
MAX_NOTE_LENGTH = 2000
# JSON may escape each Unicode code point as a pair of UTF-16 escapes.
MAX_CONFIRMATION_BYTES = 8192 + 12 * MAX_NOTE_LENGTH
EXTRA_FLAGS = ("pool", "cistern", "watering")
TICKET_MAX_AGE = 5 * 60
TICKET_SALT = "water.mobile.photo-confirm.v1"
CAPTURE_TICKET_MAX_AGE = 24 * 60 * 60
CAPTURE_TICKET_SALT = "water.mobile.photo-confirm.v2"
logger = logging.getLogger(__name__)


def _error(name, status):
    return JsonResponse({"error": name}, status=status)


def _helpers():
    # Lunch is optional; loading water should not require its app or tables.
    from lunch.mobile import _device, _lock_device_account
    return _device, _lock_device_account


def _format_value(value):
    value = Decimal(value)
    if not value.is_finite() or value < 0 or value > Decimal("9999999.999"):
        raise ValueError
    rounded = value.quantize(Decimal("0.001"))
    if rounded != value:
        raise ValueError
    return format(rounded, "f")


def _manual_value(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,7}(?:[.,][0-9]{1,3})?", value):
        value = Decimal(value.replace(",", "."))
    if not isinstance(value, Decimal):
        raise ValidationError("Bitte einen Zählerstand mit bis zu drei Nachkommastellen eingeben.",
                              code="invalid_value")
    try:
        return Decimal(_format_value(value))
    except (ValueError, InvalidOperation) as error:
        raise ValidationError("Der Zählerstand liegt außerhalb des zulässigen Bereichs.",
                              code="invalid_value") from error


def _capture_id(request):
    raw = request.headers.get("X-Water-Capture")
    if raw is None:
        return None
    if len(raw) != 36:
        raise ValueError
    capture = UUID(raw)
    if str(capture) != raw.lower():
        raise ValueError
    return capture


def _read_photo(request, limit=MAX_PHOTO_BYTES):
    if request.content_type != "image/jpeg":
        raise ValueError
    body = request.read(limit + 1)
    if len(body) > limit or not body.startswith(b"\xff\xd8\xff") or not body.endswith(b"\xff\xd9"):
        raise ValueError
    return body


def _ticket(device, account, meter, at, value, *, capture=None, manual=False):
    data = {
        "device": device.pk,
        "account": account.pk,
        "meter": meter.pk if meter is not None else None,
        "at": at.isoformat(),
        "value": value,
    }
    if capture is not None:
        data["photo"] = capture.pk
    return signing.dumps(data, salt=CAPTURE_TICKET_SALT if manual else TICKET_SALT, compress=True)


def _recognize(image):
    try:
        from .ocr import read_meter

        detected = read_meter(image)
        return (Decimal(_format_value(detected)), True) if detected is not None else (None, True)
    except (ValueError, InvalidOperation, TypeError):
        return None, True
    except ImportError:
        return None, False
    except Exception:
        # Keep the original available for manual entry even when OCR fails unexpectedly.
        logger.exception("Water meter recognition failed")
        return None, False


@csrf_exempt
@never_cache
@require_POST
def previous(request):
    try:
        device_lookup, _ = _helpers()
        device = device_lookup(request)
        if device is None:
            return _error("unauthorized", 401)
        owner_id = device.account.user_id
        at = timezone.now()
        meter = WaterMeter.for_time(owner_id, at)
        return JsonResponse({
            "label": previous_label(owner_id, meter, at),
            "latest": latest_reading(owner_id, meter, at),
        })
    except (ImportError, DatabaseError):
        return _error("mobile_unavailable", 503)


@csrf_exempt
@never_cache
@require_POST
def photo(request):
    try:
        device_lookup, lock_account = _helpers()
        device = device_lookup(request)
    except (ImportError, DatabaseError):
        return _error("mobile_unavailable", 503)
    if device is None:
        return _error("unauthorized", 401)
    try:
        capture_id = _capture_id(request)
        manual = capture_id is not None
        image = _read_photo(request, MAX_CAPTURE_BYTES if manual else MAX_PHOTO_BYTES)
    except (ValueError, UnreadablePostError):
        return _error("invalid_photo", 400)

    at = timezone.now()
    capture_id = capture_id or uuid4()
    try:
        owner_id = device.account.user_id
        existing_capture = WaterPhoto.objects.filter(owner_id=owner_id, capture_id=capture_id).exists()
        detected_value, recognition_available = (None, True) if existing_capture else _recognize(image)
        with transaction.atomic():
            account = lock_account(device)
            if account is None:
                return _error("unauthorized", 401)
            meter = WaterMeter.for_time(account.user_id, at)
            capture, created = WaterPhoto.objects.get_or_create(
                owner_id=account.user_id, capture_id=capture_id, defaults={
                    "meter": meter, "measured_at": at, "image": image, "detected_value": detected_value,
                },
            )
            if not created and bytes(capture.image) != image:
                return _error("capture_conflict", 409)
            if not created:
                meter = WaterMeter.for_time(account.user_id, capture.measured_at)
            has_meter = meter is not None and capture.meter_id in (None, meter.pk)
            value = _format_value(capture.detected_value) if capture.detected_value is not None else None
            if not manual:
                if not recognition_available:
                    return _error("ocr_unavailable", 503)
                if value is None:
                    return _error("unreadable", 422)
                if not has_meter:
                    return _error("no_meter", 409)
            ticket = _ticket(device, account, capture.meter, capture.measured_at, value, capture=capture,
                             manual=manual)
    except DatabaseError:
        return _error("mobile_unavailable", 503)

    payload = {"value": value, "ticket": ticket}
    if manual:
        payload["has_meter"] = has_meter
    return JsonResponse(payload, headers={"Cache-Control": "no-store"})


def _confirmation(request):
    if request.content_type != "application/json":
        raise ValueError
    raw = request.read(MAX_CONFIRMATION_BYTES + 1)
    if len(raw) > MAX_CONFIRMATION_BYTES:
        raise ValueError
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("ticket"), str):
        raise ValueError
    if payload.keys() - {"ticket", "value", *EXTRA_FLAGS, "note"}:
        raise ValueError
    manual = "value" in payload
    salt = CAPTURE_TICKET_SALT if manual else TICKET_SALT
    age = CAPTURE_TICKET_MAX_AGE if manual else TICKET_MAX_AGE
    ticket = signing.loads(payload["ticket"], salt=salt, max_age=age)
    fields = {"device", "account", "meter", "at", "value"}
    if not isinstance(ticket, dict) or ticket.keys() not in (fields, fields | {"photo"}):
        raise ValueError
    if manual and "photo" not in ticket:
        raise ValueError
    at = datetime.fromisoformat(ticket["at"])
    if at.utcoffset() is None:
        raise ValueError
    if manual:
        value = _manual_value(payload["value"])
    else:
        value = Decimal(ticket["value"])
        if _format_value(value) != ticket["value"]:
            raise ValueError
    return ticket, at, value, {key: val for key, val in payload.items() if key not in ("ticket", "value")}


def _validated_extras(payload):
    if payload.keys() - {*EXTRA_FLAGS, "note"}:
        raise ValidationError("Unbekannte Zusatzangabe.", code="invalid_extras")
    extras = {key: payload[key] for key in EXTRA_FLAGS if key in payload}
    if any(not isinstance(flag, bool) for flag in extras.values()):
        raise ValidationError("Ungültige Angaben zu Zusatzverbrauchern.", code="invalid_extras")
    if "note" in payload:
        note = payload["note"]
        if not isinstance(note, str) or len(note) > MAX_NOTE_LENGTH or re.search(r"[\x00\ud800-\udfff]", note):
            raise ValidationError("Ungültige Bemerkung.", code="invalid_extras")
        extras["note"] = note.strip()
    return extras


def _meter_for_reading(owner_id, at, meter_id):
    active = WaterMeter.for_time(owner_id, at)
    if active is None or (meter_id is not None and active.pk != meter_id):
        raise ValidationError("Für den Aufnahmezeitpunkt ist kein passender Wasserzähler hinterlegt.",
                              code="invalid_ticket")
    meter = WaterMeter.objects.select_for_update().defer("photo").filter(pk=active.pk, owner_id=owner_id).first()
    if (meter is None or (meter.installed_at is not None and meter.installed_at > at)
            or (meter.removed_at is not None and meter.removed_at <= at)):
        raise ValidationError("Für den Aufnahmezeitpunkt ist kein passender Wasserzähler hinterlegt.",
                              code="invalid_ticket")
    return meter


def _matches(reading, value, extras):
    # Older clients omit the optional fields. A retry must never overwrite
    # details edited in the web app, or silently accept conflicting changes.
    return reading.value == value and all(getattr(reading, key) == val for key, val in extras.items())


def _save_reading(owner_id, meter, at, value, extras):
    existing = Reading.objects.select_for_update().filter(owner_id=owner_id, measured_at=at).first()
    if existing is not None:
        if existing.meter_id == meter.pk and _matches(existing, value, extras):
            return existing
        raise ValidationError("Für diesen Zeitpunkt gibt es bereits eine andere Ablesung.", code="reading_conflict")

    previous = meter.readings.filter(measured_at__lt=at).order_by("-measured_at").first()
    following = meter.readings.filter(measured_at__gt=at).order_by("measured_at").first()
    floor = previous.value if previous is not None else meter.initial_value
    ceiling = following.value if following is not None else meter.final_value
    if (floor is not None and value < floor) or (ceiling is not None and value > ceiling):
        raise ValidationError("Der Zählerstand passt zeitlich nicht zu den vorhandenen Zählerständen.",
                              code="value_conflict")
    reading = Reading(owner_id=owner_id, meter=meter, measured_at=at, value=value, **extras)
    try:
        with transaction.atomic():
            reading.full_clean()
            reading.save(force_insert=True)
    except (ValidationError, IntegrityError) as error:
        existing = Reading.objects.filter(owner_id=owner_id, measured_at=at).first()
        if existing is None or existing.meter_id != meter.pk or not _matches(existing, value, extras):
            raise ValidationError("Für diesen Zeitpunkt gibt es bereits eine andere Ablesung.",
                                  code="reading_conflict") from error
        return existing
    return reading


@transaction.atomic
def store_photo_reading(photo, value, *, extras=None):
    """Save a reading for an already owner-scoped photo, or return an identical saved reading."""
    value = _manual_value(value)
    extras = _validated_extras(extras or {})
    capture = WaterPhoto.objects.select_for_update().defer("image").filter(
        owner_id=photo.owner_id, pk=photo.pk,
    ).first()
    if capture is None:
        raise ValidationError("Das Foto ist nicht mehr verfügbar.", code="invalid_ticket")
    if capture.reading_id is not None:
        reading = Reading.objects.select_for_update().get(pk=capture.reading_id, owner_id=capture.owner_id)
        if reading.measured_at == capture.measured_at and _matches(reading, value, extras):
            return reading
        raise ValidationError("Zu diesem Foto wurde bereits eine abweichende Ablesung gespeichert.",
                              code="reading_conflict")
    meter = _meter_for_reading(capture.owner_id, capture.measured_at, capture.meter_id)
    reading = _save_reading(capture.owner_id, meter, capture.measured_at, value, extras)
    if WaterPhoto.objects.filter(reading_id=reading.pk).exclude(pk=capture.pk).exists():
        raise ValidationError("Diese Ablesung ist bereits mit einem anderen Foto verbunden.",
                              code="reading_conflict")
    capture.meter = meter
    capture.reading = reading
    capture.save(update_fields=["meter", "reading"])
    return reading


@csrf_exempt
@never_cache
@require_POST
def save_photo(request):
    try:
        device_lookup, lock_account = _helpers()
        device = device_lookup(request)
    except (ImportError, DatabaseError):
        return _error("mobile_unavailable", 503)
    if device is None:
        return _error("unauthorized", 401)
    try:
        ticket, at, value, extras = _confirmation(request)
    except ValidationError as error:
        return _error(error.code, 400)
    except (ValueError, TypeError, InvalidOperation, RecursionError, signing.BadSignature):
        return _error("invalid_ticket", 400)
    if ticket["device"] != device.pk or ticket["account"] != device.account_id:
        return _error("unauthorized", 401)

    try:
        with transaction.atomic():
            account = lock_account(device)
            if account is None or account.pk != ticket["account"]:
                return _error("unauthorized", 401)
            if "photo" in ticket:
                capture = WaterPhoto.objects.defer("image").filter(pk=ticket["photo"], owner_id=account.user_id,
                                                                  measured_at=at).first()
                if capture is None or (ticket["meter"] is not None and ticket["meter"] != capture.meter_id):
                    return _error("invalid_ticket", 409)
                reading = store_photo_reading(capture, value, extras=extras)
            else:
                # A legacy ticket issued immediately before a server update has no archived photo.
                meter = _meter_for_reading(account.user_id, at, ticket["meter"])
                reading = _save_reading(account.user_id, meter, at, value, _validated_extras(extras))
            now = timezone.now()
            latest = latest_reading(account.user_id, WaterMeter.for_time(account.user_id, now), now)
    except ValidationError as error:
        return _error(error.code, 400 if error.code in ("invalid_value", "invalid_extras") else 409)
    except DatabaseError:
        return _error("mobile_unavailable", 503)
    return JsonResponse({"ok": True, "value": _format_value(reading.value), "latest": latest,
                         "reading_id": reading.pk, "measured_at": reading.measured_at.isoformat()})
