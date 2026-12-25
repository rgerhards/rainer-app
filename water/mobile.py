"""Paired Android endpoints for recognizing and saving a water-meter reading."""
import json
from datetime import datetime
from decimal import Decimal, InvalidOperation

from django.core import signing
from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, transaction
from django.http import JsonResponse, UnreadablePostError
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import Reading, WaterMeter


MAX_PHOTO_BYTES = 2 * 1024 * 1024
TICKET_MAX_AGE = 5 * 60
TICKET_SALT = "water.mobile.photo-confirm.v1"


def _error(name, status):
    return JsonResponse({"error": name}, status=status)


def _helpers():
    # Lunch is optional; loading water should not require its app or tables.
    from lunch.mobile import _device, _lock_device_account
    return _device, _lock_device_account


def _format_value(value):
    value = Decimal(value)
    if not value.is_finite() or value < 0 or value > Decimal("99999999.999"):
        raise ValueError
    rounded = value.quantize(Decimal("0.001"))
    if rounded != value:
        raise ValueError
    return format(rounded, "f")


def _read_photo(request):
    if request.content_type != "image/jpeg":
        raise ValueError
    body = request.read(MAX_PHOTO_BYTES + 1)
    if len(body) > MAX_PHOTO_BYTES or not body.startswith(b"\xff\xd8\xff") or not body.endswith(b"\xff\xd9"):
        raise ValueError
    return body


def _ticket(device, account, meter, at, value):
    return signing.dumps({
        "device": device.pk,
        "account": account.pk,
        "meter": meter.pk,
        "at": at.isoformat(),
        "value": value,
    }, salt=TICKET_SALT, compress=True)


@csrf_exempt
@never_cache
@require_POST
def photo(request):
    try:
        device_lookup, lock_account = _helpers()
    except ImportError:
        return _error("mobile_unavailable", 503)
    try:
        device = device_lookup(request)
    except DatabaseError:
        return _error("mobile_unavailable", 503)
    if device is None:
        return _error("unauthorized", 401)
    try:
        image = _read_photo(request)
    except (ValueError, UnreadablePostError):
        return _error("invalid_photo", 400)

    try:
        from .ocr import read_meter
    except ImportError:
        return _error("ocr_unavailable", 503)
    try:
        detected = read_meter(image)
        if detected is None:
            return _error("unreadable", 422)
        value = _format_value(detected)
    except (ValueError, InvalidOperation, TypeError):
        return _error("unreadable", 422)

    at = timezone.now()
    try:
        with transaction.atomic():
            account = lock_account(device)
            if account is None:
                return _error("unauthorized", 401)
            meter = WaterMeter.for_time(account.user_id, at)
            if meter is None:
                return _error("no_meter", 409)
            ticket = _ticket(device, account, meter, at, value)
    except DatabaseError:
        return _error("mobile_unavailable", 503)
    response = JsonResponse({"value": value, "ticket": ticket})
    response["Cache-Control"] = "no-store"
    return response


def _confirmation(request):
    if request.content_type != "application/json":
        raise ValueError
    raw = request.read(8193)
    if len(raw) > 8192:
        raise ValueError
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict) or payload.keys() != {"ticket"} or not isinstance(payload["ticket"], str):
        raise ValueError
    ticket = signing.loads(payload["ticket"], salt=TICKET_SALT, max_age=TICKET_MAX_AGE)
    if not isinstance(ticket, dict) or ticket.keys() != {"device", "account", "meter", "at", "value"}:
        raise ValueError
    at = datetime.fromisoformat(ticket["at"])
    if at.utcoffset() is None:
        raise ValueError
    value = Decimal(ticket["value"])
    if _format_value(value) != ticket["value"]:
        raise ValueError
    return ticket, at, value


@csrf_exempt
@never_cache
@require_POST
def save_photo(request):
    try:
        device_lookup, lock_account = _helpers()
    except ImportError:
        return _error("mobile_unavailable", 503)
    try:
        device = device_lookup(request)
    except DatabaseError:
        return _error("mobile_unavailable", 503)
    if device is None:
        return _error("unauthorized", 401)
    try:
        ticket, at, value = _confirmation(request)
    except (ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError, InvalidOperation, RecursionError,
            signing.BadSignature, signing.SignatureExpired):
        return _error("invalid_ticket", 400)
    if ticket["device"] != device.pk or ticket["account"] != device.account_id:
        return _error("unauthorized", 401)

    try:
        with transaction.atomic():
            account = lock_account(device)
            if account is None or account.pk != ticket["account"]:
                return _error("unauthorized", 401)
            meter = WaterMeter.objects.select_for_update().filter(pk=ticket["meter"], owner_id=account.user_id).first()
            active_meter = WaterMeter.for_time(account.user_id, at)
            if meter is None or active_meter is None or active_meter.pk != meter.pk:
                return _error("invalid_ticket", 409)
            existing = Reading.objects.select_for_update().filter(owner_id=account.user_id, measured_at=at).first()
            if existing is not None:
                if existing.meter_id == meter.pk and existing.value == value:
                    return JsonResponse({"ok": True, "value": _format_value(existing.value),
                                         "reading_id": existing.pk, "measured_at": existing.measured_at.isoformat()})
                return _error("reading_conflict", 409)

            previous = meter.readings.filter(measured_at__lt=at).order_by("-measured_at").first()
            floor = previous.value if previous is not None else meter.initial_value
            following = meter.readings.filter(measured_at__gt=at).order_by("measured_at").first()
            if (floor is not None and value < floor) or (following is not None and value > following.value):
                return _error("value_conflict", 409)
            reading = Reading(owner_id=account.user_id, meter=meter, measured_at=at, value=value)
            try:
                with transaction.atomic():
                    reading.full_clean()
                    reading.save(force_insert=True)
            except (ValidationError, IntegrityError):
                existing = Reading.objects.filter(owner_id=account.user_id, measured_at=at).first()
                if existing is None or existing.meter_id != meter.pk or existing.value != value:
                    return _error("reading_conflict", 409)
                reading = existing
    except DatabaseError:
        return _error("mobile_unavailable", 503)
    return JsonResponse({"ok": True, "value": _format_value(reading.value),
                         "reading_id": reading.pk, "measured_at": reading.measured_at.isoformat()})
