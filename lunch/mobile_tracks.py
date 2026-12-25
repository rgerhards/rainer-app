from django.apps import apps
from django.db import transaction
from django.http import JsonResponse, UnreadablePostError
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_POST

from .mobile import (
    UNIX_EPOCH, _bounded_int, _bounded_number, _device, _error, _json,
    _lock_device_account, _optional_number, _recorded_at, _uuid,
)


MAX_JSON_BYTES = 3 * 1024 * 1024
MAX_POINTS = 10_000
TRACK_KEYS = {"client_id", "started_at", "ended_at", "end_reason", "points"}
POINT_KEYS = {"recorded_at", "latitude", "longitude"}
POINT_OPTIONAL_KEYS = {"accuracy_m", "altitude_m", "altitude_wgs84_m", "vertical_accuracy_m", "battery_percent"}


@sensitive_variables()
def _recording(payload, end_reasons):
    if payload.keys() != TRACK_KEYS:
        raise ValueError
    client_id = _uuid(payload["client_id"])
    started_at = _recorded_at(payload["started_at"])
    ended_at = _recorded_at(payload["ended_at"])
    end_reason = payload["end_reason"]
    if not UNIX_EPOCH <= started_at <= ended_at or ended_at.year >= 9999:
        raise ValueError
    if not isinstance(end_reason, str) or end_reason not in end_reasons:
        raise ValueError
    rows = payload["points"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_POINTS:
        raise ValueError

    previous_time = started_at
    points = []
    for row in rows:
        if not isinstance(row, dict) or not POINT_KEYS <= row.keys() <= POINT_KEYS | POINT_OPTIONAL_KEYS:
            raise ValueError
        instant = _recorded_at(row["recorded_at"])
        if not previous_time <= instant <= ended_at:
            raise ValueError
        previous_time = instant
        battery = row.get("battery_percent")
        points.append({
            "recorded_at": instant,
            "latitude": _bounded_number(row["latitude"], -90, 90),
            "longitude": _bounded_number(row["longitude"], -180, 180),
            "accuracy_m": _optional_number(row.get("accuracy_m"), 0),
            "altitude_m": _optional_number(row.get("altitude_m")),
            "altitude_wgs84_m": _optional_number(row.get("altitude_wgs84_m")),
            "vertical_accuracy_m": _optional_number(row.get("vertical_accuracy_m"), 0),
            "battery_percent": None if battery is None else _bounded_int(battery, 0, 100),
        })
    return client_id, started_at, ended_at, end_reason, points


@csrf_exempt
@never_cache
@require_POST
@sensitive_variables()
def upload_track(request):
    device = _device(request)
    if device is None:
        return _error("unauthorized", 401)
    if not apps.is_installed("tracks"):
        return _error("tracks_unavailable", 503)

    from tracks.android_recordings import END_REASONS, build_gpx, recording_defaults, store_recording

    try:
        recording = _recording(_json(request, max_bytes=MAX_JSON_BYTES), END_REASONS)
        defaults = recording_defaults(build_gpx(*recording))
    except (ValueError, OverflowError, UnreadablePostError, RecursionError):
        return _error("invalid_request", 400)

    with transaction.atomic():
        account = _lock_device_account(device)
        if account is None:
            return _error("unauthorized", 401)
        track, created = store_recording(account.user_id, recording[0], defaults)
        if track.source_sha256 != defaults["source_sha256"]:
            return _error("track_conflict", 409)
    return JsonResponse({"track_id": track.pk, "created": created})
