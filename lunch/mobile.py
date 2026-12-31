import base64
import json
import math
import re
import secrets
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models import F
from django.forms import ValidationError
from django.http import FileResponse, Http404, JsonResponse, UnreadablePostError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST, require_safe

from accounts.models import Account
from accounts.services import rate_limited
from core.modules import active_modules

from . import vehicles, wifi_places
from .forms import LunchEntryForm
from .images import PHOTO_MAX_BYTES, normalize_dish_photo
from .models import (
    DeparturePreferences, LocationDiaryPoint, LocationMeasurement, LocationRest, LunchEntry,
    MobileDevice, MobileWrite, PowerEvent, WifiMidnightPoint,
)


CODE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_ALIASES = str.maketrans({"I": "1", "L": "1", "O": "0"})
CODE_LIFETIME = timedelta(minutes=10)
PHOTO_BASE64_LIMIT = 4 * ((PHOTO_MAX_BYTES + 2) // 3)
MAX_JSON_BYTES = PHOTO_BASE64_LIMIT + 60_000
LOCATION_BATCH_SIZE = 100
DIARY_JSON_BYTES = 64_000
MEASUREMENT_JSON_BYTES = 64_000
REST_JSON_BYTES = 160_000
DIAGNOSTICS_JSON_BYTES = 64_000
WIFI_PLACES_JSON_BYTES = 1_048_576
ACTIVITY_SAMPLE_SCORES = frozenset({"vehicle", "bike", "foot", "still", "unknown", "tilt", "walk", "run"})
UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
APK_PATH = Path(__file__).with_name("rainer-lunch.apk")


def _digest(purpose, value):
    return salted_hmac(f"lunch.mobile.{purpose}", value, algorithm="sha256").hexdigest()


def _error(name, status):
    return JsonResponse({"error": name}, status=status)


def _json(request, max_bytes=MAX_JSON_BYTES):
    if request.content_type != "application/json":
        raise ValueError
    body = request.read(max_bytes + 1)
    if len(body) > max_bytes:
        raise ValueError
    data = json.loads(body.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError
    return data


def lock_active_account(account_id):
    return (
        Account.objects.select_for_update(of=("self",))
        .filter(pk=account_id, emergency=False, user__is_active=True)
        .only("epoch", "user_id", "module_keys").first()
    )


def _devices():
    return MobileDevice.objects.filter(
        account_epoch=F("account__epoch"), account__emergency=False, account__user__is_active=True,
    )


def _device(request):
    if hasattr(request, "paired_device"):
        return request.paired_device
    header = request.headers.get("Authorization", "")
    match = re.fullmatch(r"Bearer ([a-zA-Z0-9_-]{43})", header, flags=re.IGNORECASE)
    if match is None:
        return None
    return _devices().filter(token_digest=_digest("token", match[1])).select_related("account__user").first()


@never_cache
@require_GET
def modules(request):
    device = _device(request)
    if device is None:
        return _error("unauthorized", 401)
    module_keys = [module.key for module in active_modules(device.account.user)]
    profile = {
        "modules": module_keys,
        "account": str(device.account.handle),
    }
    if "timeline" in module_keys:
        settings = DeparturePreferences.objects.filter(user_id=device.account.user_id).first() or DeparturePreferences()
        profile["departure_settings"] = {
            "enabled": settings.enabled,
            "duration_minutes": settings.duration_minutes,
            "interval_seconds": settings.interval_seconds,
        }
    return JsonResponse(profile)


def _lock_device_account(device):
    # Recheck after acquiring the lock shared with revocation and web edits.
    account = lock_active_account(device.account_id)
    if (
        account is None
        or (hasattr(device, "required_module") and device.required_module not in account.module_keys)
        or not MobileDevice.objects.filter(
            pk=device.pk, token_digest=device.token_digest, account_epoch=account.epoch,
        ).exists()
    ):
        return None
    return account


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def manage(request):
    if request.method == "POST":
        return _create_code(request)
    return _manage_page(request)


def _manage_page(request, pairing_code=None):
    devices = _devices().filter(account=request.account, paired_at__isnull=False).order_by("-paired_at")
    return render(request, "lunch/mobile.html", {
        "devices": devices, "pairing_code": pairing_code, "apk_available": APK_PATH.is_file(),
    })


@login_required
@never_cache
@require_safe
def download(request):
    try:
        package = APK_PATH.open("rb")
    except FileNotFoundError as error:
        raise Http404 from error
    return FileResponse(package, as_attachment=True, content_type="application/vnd.android.package-archive")


@transaction.atomic
def _create_code(request):
    account = lock_active_account(request.account.pk)
    if account is None or account.epoch != request.account.epoch:
        return _error("unauthorized", 401)
    MobileDevice.objects.filter(account=account, paired_at__isnull=True).delete()
    expires = timezone.now() + CODE_LIFETIME
    while True:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(10))
        code_digest = _digest("code", code)
        try:
            with transaction.atomic():
                MobileDevice.objects.create(
                    account=account, account_epoch=account.epoch, code_digest=code_digest, expires_at=expires,
                )
        except IntegrityError:
            if not MobileDevice.objects.filter(code_digest=code_digest).exists():
                raise
        else:
            break
    return _manage_page(request, f"{code[:5]}-{code[5:]}")


@login_required
@never_cache
@require_POST
@transaction.atomic
def revoke(request, pk):
    account = lock_active_account(request.account.pk)
    if account is None or account.epoch != request.account.epoch:
        return _error("unauthorized", 401)
    device = get_object_or_404(MobileDevice, pk=pk, account=account, paired_at__isnull=False)
    device.delete()
    messages.success(request, "Das Gerät wurde getrennt.")
    return redirect("lunch:mobile_manage")


@csrf_exempt
@never_cache
@require_POST
def pair(request):
    try:
        submitted = _json(request, max_bytes=256).get("code")
        if not isinstance(submitted, str) or not re.fullmatch(r"[a-zA-Z0-9]{5}-?[a-zA-Z0-9]{5}", submitted.strip()):
            raise ValueError
    except (ValueError, UnreadablePostError, RecursionError):
        return _error("invalid_request", 400)
    if rate_limited(request, "lunch_mobile_pair"):
        return _error("try_later", 429)
    code = submitted.strip().upper().replace("-", "").translate(CODE_ALIASES)
    digest = _digest("code", code)
    pending = _devices().filter(code_digest=digest, expires_at__gt=timezone.now()).first()
    if pending is None:
        return _error("invalid_code", 401)
    with transaction.atomic():
        account = lock_active_account(pending.account_id)
        if account is None or account.epoch != pending.account_epoch:
            return _error("invalid_code", 401)
        device = MobileDevice.objects.filter(pk=pending.pk, code_digest=digest, expires_at__gt=timezone.now()).first()
        if device is None:
            return _error("invalid_code", 401)
        token = secrets.token_urlsafe(32)
        device.code_digest = None
        device.token_digest = _digest("token", token)
        device.paired_at = timezone.now()
        device.save(update_fields=["code_digest", "token_digest", "paired_at"])
    return JsonResponse({"token": token})


@never_cache
@require_GET
def data(request):
    device = _device(request)
    if device is None:
        return _error("unauthorized", 401)
    today = timezone.localdate()
    entries = LunchEntry.objects.filter(
        owner_id=device.account.user_id, date__range=(today - timedelta(days=13), today),
    )
    return JsonResponse({"entries": [
        {
            "date": entry.date.isoformat(),
            "meal": entry.meal,
            "comment": entry.comment,
            "photo": base64.b64encode(entry.photo).decode("ascii") if entry.photo else "",
            "version": str(entry.version),
        }
        for entry in entries
    ]})


def _uuid(value, *, optional=False):
    if optional and value == "":
        return None
    if not isinstance(value, str) or len(value) != 36:
        raise ValueError
    return UUID(value)


def _bounded_number(value, minimum, maximum):
    if type(value) not in (int, float):
        raise ValueError
    number = float(value)
    if not math.isfinite(number) or not minimum <= number <= maximum:
        raise ValueError
    return number


def _location_batch(request, key, max_bytes):
    payload = _json(request, max_bytes=max_bytes)
    if payload.keys() != {key}:
        raise ValueError
    batch = payload[key]
    if not isinstance(batch, list) or len(batch) > LOCATION_BATCH_SIZE:
        raise ValueError
    return batch


def _recorded_at(value):
    if type(value) is not int:
        raise ValueError
    return UNIX_EPOCH + timedelta(milliseconds=value)


def _optional_number(value, minimum=-math.inf):
    return None if value is None else _bounded_number(value, minimum, math.inf)


def _app_version(row):
    if "app_version" not in row:
        return None
    version = row["app_version"]
    component = r"(?:0|[1-9][0-9]{0,2})"
    if not isinstance(version, str) or not re.fullmatch(rf"{component}\.{component}\.{component}", version):
        raise ValueError
    if any(int(part) > 255 for part in version.split(".")):
        raise ValueError
    return version


def _diary_points(request, account_id):
    required_keys = {"id", "time", "lat", "lon", "accuracy"}
    allowed_keys = required_keys | {
        "session", "missed", "altitude_wgs84_m", "vertical_accuracy_m", "altitude_msl_m", "msl_accuracy_m",
        "msl_calculated", "app_version",
    }
    by_id = {}
    for point in _location_batch(request, "diary", DIARY_JSON_BYTES):
        if not isinstance(point, dict) or not required_keys <= point.keys() <= allowed_keys:
            raise ValueError
        session = point.get("session")
        missed = point.get("missed", False)
        if not isinstance(missed, bool):
            raise ValueError
        altitude_msl = _optional_number(point.get("altitude_msl_m"))
        msl_calculated = point.get("msl_calculated")
        if msl_calculated is not None and (type(msl_calculated) is not bool or altitude_msl is None):
            raise ValueError
        point_id = _uuid(point["id"])
        by_id.setdefault(point_id, LocationDiaryPoint(
            account_id=account_id,
            app_version=_app_version(point),
            point_id=point_id,
            session_id=_uuid(session) if session is not None else None,
            missed=missed,
            recorded_at=_recorded_at(point["time"]),
            latitude=_bounded_number(point["lat"], -90, 90),
            longitude=_bounded_number(point["lon"], -180, 180),
            accuracy=_bounded_number(point["accuracy"], 0, math.inf),
            altitude_wgs84_m=_optional_number(point.get("altitude_wgs84_m")),
            vertical_accuracy_m=_optional_number(point.get("vertical_accuracy_m"), 0),
            altitude_msl_m=altitude_msl,
            msl_accuracy_m=_optional_number(point.get("msl_accuracy_m"), 0),
            msl_calculated=msl_calculated,
        ))
    return by_id


def _bounded_int(value, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError
    return value


def _location_measurements(request, account_id):
    keys = {"id", "session", "time", "duration_ms", "battery", "plugged", "mode", "result",
            "point", "accuracy", "interval_s", "target_m"}
    periodic_keys = {"planned_at", "started_at", "idle_mode", "trigger", "missed_intervals"}
    extended_keys = keys | periodic_keys
    by_id = {}
    for measurement in _location_batch(request, "measurements", MEASUREMENT_JSON_BYTES):
        if not isinstance(measurement, dict):
            raise ValueError
        provided_keys = measurement.keys() - {"app_version"}
        has_timing = extended_keys <= provided_keys <= extended_keys | {"end_idle_mode"}
        if not has_timing and provided_keys != keys:
            raise ValueError
        battery = measurement["battery"]
        plugged = measurement["plugged"]
        mode = measurement["mode"]
        result = measurement["result"]
        point = measurement["point"]
        accuracy = measurement["accuracy"]
        if plugged is not None and not isinstance(plugged, bool):
            raise ValueError
        if mode not in LocationMeasurement.Mode.values or result not in LocationMeasurement.Result.values:
            raise ValueError
        recorded_at = _recorded_at(measurement["time"])
        timing = {}
        if has_timing:
            if mode != LocationMeasurement.Mode.PERIODIC:
                raise ValueError
            planned_at = _recorded_at(measurement["planned_at"])
            started_at = _recorded_at(measurement["started_at"])
            if not planned_at <= started_at <= recorded_at:
                raise ValueError
            idle_mode = measurement["idle_mode"]
            end_idle_mode = measurement.get("end_idle_mode")
            trigger = measurement["trigger"]
            idle_modes = LocationMeasurement.IdleMode.values
            if idle_mode not in idle_modes or (end_idle_mode is not None and end_idle_mode not in idle_modes):
                raise ValueError
            if trigger not in LocationMeasurement.Trigger.values:
                raise ValueError
            timing = {
                "planned_at": planned_at,
                "started_at": started_at,
                "idle_mode": idle_mode,
                "end_idle_mode": end_idle_mode,
                "trigger": trigger,
                "missed_intervals": _bounded_int(measurement["missed_intervals"], 0, 2**31 - 1),
            }
        if accuracy is not None:
            accuracy = _bounded_number(accuracy, 0, math.inf)
            if accuracy == 0:
                raise ValueError
        measurement_id = _uuid(measurement["id"])
        by_id.setdefault(measurement_id, LocationMeasurement(
            account_id=account_id,
            app_version=_app_version(measurement),
            measurement_id=measurement_id,
            session_id=_uuid(measurement["session"]),
            recorded_at=recorded_at,
            duration_ms=_bounded_int(measurement["duration_ms"], 0, 2**63 - 1),
            battery=_bounded_int(battery, 0, 100) if battery is not None else None,
            plugged=plugged,
            mode=mode,
            result=result,
            point_id=_uuid(point) if point is not None else None,
            accuracy=accuracy,
            interval_s=_bounded_int(measurement["interval_s"], 1, 2**31 - 1),
            target_m=_bounded_int(measurement["target_m"], 1, 2**31 - 1),
            **timing,
        ))
    return by_id


REST_POI_POSITION = {"poi_lat", "poi_lon", "poi_radius"}
REST_POI_FIELDS = {"poi_id", "poi_area"} | REST_POI_POSITION


def _rest_label(value, max_length):
    if not isinstance(value, str) or len(value) > max_length:
        raise ValueError
    if any(ord(char) < 32 or 0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise ValueError
    return value.strip()


def _rest_poi(phase, sensor, place):
    fields = phase.keys() & REST_POI_FIELDS
    if not fields:
        return {}
    if sensor != LocationRest.Sensor.WIFI or not place or "poi_id" not in fields:
        raise ValueError
    poi = {"poi_id": _uuid(phase["poi_id"])}
    position = fields & REST_POI_POSITION
    if position:
        if position != REST_POI_POSITION:
            raise ValueError
        poi.update(
            poi_lat=_bounded_number(phase["poi_lat"], -90, 90),
            poi_lon=_bounded_number(phase["poi_lon"], -180, 180),
            poi_radius=_bounded_int(phase["poi_radius"], 25, 1000),
        )
    if "poi_area" in fields:
        area = _rest_label(phase["poi_area"], 60)
        if not position or not area:
            raise ValueError
        poi["poi_area"] = area
    return poi


ONGOING_WIFI_REST = "ongoing"
REST_IDENTITY_FIELDS = (
    "sensor", "session_id", "started_at", "before_id", "place",
    "poi_id", "poi_lat", "poi_lon", "poi_radius", "poi_area",
)
REST_PROGRESS_FIELDS = ("ended_at", "reason", "after_id", "battery_end", "plugged_end")


def _rest_continues(previous, incoming):
    return (
        previous.reason == ONGOING_WIFI_REST
        and all(getattr(previous, field) == getattr(incoming, field) for field in REST_IDENTITY_FIELDS)
        and (incoming.reason != ONGOING_WIFI_REST or incoming.ended_at > previous.ended_at)
    )


def _rest_phases(request, account_id):
    keys = {
        "id", "session", "start", "end", "before", "after", "battery_start", "battery_end",
        "plugged_start", "plugged_end", "sensor", "reason", "interval_s",
    }
    sensor_type = LocationRest.Sensor
    end_reason = LocationRest.Reason
    doze_reasons = {end_reason.AWAKE, end_reason.STOP, end_reason.INTERRUPTED}
    doze_state_reasons = doze_reasons | {end_reason.TRANSITION}
    reasons_by_sensor = {
        sensor_type.STATIONARY_MOTION: {
            end_reason.MOTION, end_reason.STOP, end_reason.DISABLED, end_reason.INTERRUPTED,
        },
        sensor_type.WIFI: {
            end_reason.DISCONNECTED, end_reason.CHANGED, end_reason.STOP,
            end_reason.DISABLED, end_reason.INTERRUPTED, ONGOING_WIFI_REST,
        },
        sensor_type.DOZE: doze_reasons,
        sensor_type.LIGHT_DOZE: doze_state_reasons,
        sensor_type.DEEP_DOZE: doze_state_reasons,
    }
    by_id = {}
    for phase in _location_batch(request, "rests", REST_JSON_BYTES):
        if not isinstance(phase, dict) or phase.keys() - ({"place", "app_version"} | REST_POI_FIELDS) != keys:
            raise ValueError
        started_at = _recorded_at(phase["start"])
        ended_at = _recorded_at(phase["end"])
        if ended_at < started_at:
            raise ValueError
        battery_start = phase["battery_start"]
        battery_end = phase["battery_end"]
        plugged_start = phase["plugged_start"]
        plugged_end = phase["plugged_end"]
        if any(value is not None and not isinstance(value, bool) for value in (plugged_start, plugged_end)):
            raise ValueError
        before = phase["before"]
        after = phase["after"]
        sensor = phase["sensor"]
        reason = phase["reason"]
        if not isinstance(sensor, str) or not isinstance(reason, str):
            raise ValueError
        if reason not in reasons_by_sensor.get(sensor, ()):
            raise ValueError
        if reason == ONGOING_WIFI_REST and after is not None:
            raise ValueError
        if sensor != sensor_type.WIFI and "place" in phase:
            raise ValueError
        place = _rest_label(phase.get("place", ""), 80)
        rest_id = _uuid(phase["id"])
        incoming = LocationRest(
            account_id=account_id,
            app_version=_app_version(phase),
            rest_id=rest_id,
            session_id=_uuid(phase["session"]),
            started_at=started_at,
            ended_at=ended_at,
            before_id=_uuid(before) if before is not None else None,
            after_id=_uuid(after) if after is not None else None,
            battery_start=_bounded_int(battery_start, 0, 100) if battery_start is not None else None,
            battery_end=_bounded_int(battery_end, 0, 100) if battery_end is not None else None,
            plugged_start=plugged_start,
            plugged_end=plugged_end,
            sensor=sensor,
            reason=reason,
            place=place,
            interval_s=_bounded_int(phase["interval_s"], 1, 2**31 - 1),
            **_rest_poi(phase, sensor, place),
        )
        previous = by_id.get(rest_id)
        if previous is None or _rest_continues(previous, incoming):
            by_id[rest_id] = incoming
    return by_id


def _save_rest_phases(account_id, batch):
    if not batch:
        return
    LocationRest.objects.bulk_create(batch.values(), ignore_conflicts=True)
    wifi_ids = [key for key, row in batch.items() if row.sensor == "wifi"]
    if not wifi_ids:
        return
    stays = LocationRest.objects.filter(account_id=account_id, rest_id__in=wifi_ids, sensor="wifi")
    updates, points = [], []
    zone = timezone.get_default_timezone()
    for previous in stays:
        incoming = batch[previous.rest_id]
        if _rest_continues(previous, incoming):
            for field in REST_PROGRESS_FIELDS:
                setattr(previous, field, getattr(incoming, field))
            updates.append(previous)
        if previous.poi_lat is None or previous.poi_lon is None:
            continue
        # The stored visit is authoritative even when a client replays a stale packet.
        first = previous.started_at.astimezone(zone).date()
        last = previous.ended_at.astimezone(zone).date()
        # Bound work for malformed dates. Normal recording sessions are much shorter.
        if (last - first).days > 366:
            continue
        for offset in range(1, (last - first).days + 1):
            midnight = datetime.combine(first + timedelta(days=offset), datetime.min.time(), zone)
            if midnight < previous.ended_at:
                points.append(WifiMidnightPoint(
                    stay=previous, recorded_at=midnight, confirmed_at=previous.ended_at,
                    latitude=previous.poi_lat, longitude=previous.poi_lon,
                ))
    LocationRest.objects.bulk_update(updates, REST_PROGRESS_FIELDS)
    WifiMidnightPoint.objects.bulk_create(points, ignore_conflicts=True, batch_size=500)


def _power_events(request, account_id):
    flags = {"deep_idle", "interactive", "locked", "power_save", "home_test"}
    optional_flags = {"light_idle", "plugged"}
    keys = {"id", "session", "time", "kind", "elapsed_ms", "battery"} | flags | optional_flags
    wifi_fields = {"wifi_tag", "wifi_known"}
    bt_fields = {"bt_tag", "bt_type"}
    allowed = keys | {"activity_elapsed_ms", "app_version", "confidences"} | wifi_fields | bt_fields
    by_id = {}
    for event in _location_batch(request, "events", DIAGNOSTICS_JSON_BYTES):
        if not isinstance(event, dict) or not keys <= event.keys() <= allowed:
            raise ValueError
        if any(type(event[key]) is not bool for key in flags):
            raise ValueError
        if any(event[key] is not None and type(event[key]) is not bool for key in optional_flags):
            raise ValueError
        kind = event["kind"]
        if kind not in PowerEvent.Kind.values:
            raise ValueError
        wifi_tag = event.get("wifi_tag")
        wifi_known = event.get("wifi_known")
        if wifi_fields & event.keys():
            if kind not in PowerEvent.WIFI_IDENTITY_KINDS or type(wifi_known) is not bool:
                raise ValueError
            if not isinstance(wifi_tag, str) or re.fullmatch(r"[0-9a-f]{16}", wifi_tag) is None:
                raise ValueError
        bt_tag = event.get("bt_tag")
        bt_type = event.get("bt_type")
        if kind in PowerEvent.BLUETOOTH_KINDS:
            if not isinstance(bt_tag, str) or re.fullmatch(r"[0-9a-f]{16}", bt_tag) is None:
                raise ValueError
            if "bt_type" in event and bt_type not in PowerEvent.BluetoothType.values:
                raise ValueError
        elif bt_fields & event.keys():
            raise ValueError
        recorded_at = _recorded_at(event["time"])
        elapsed_ms = _bounded_int(event["elapsed_ms"], 0, 2**63 - 1)
        activity_elapsed_ms = event.get("activity_elapsed_ms")
        if kind == PowerEvent.Kind.ACTIVITY_SAMPLE or kind in PowerEvent.ACTIVITY_KINDS:
            activity_elapsed_ms = _bounded_int(activity_elapsed_ms, 0, elapsed_ms)
            # Ensure the reconstructed wall-clock time is representable.
            _recorded_at(event["time"] - (elapsed_ms - activity_elapsed_ms))
        elif activity_elapsed_ms is not None:
            raise ValueError
        confidences = None
        if kind == PowerEvent.Kind.ACTIVITY_SAMPLE:
            scores = event.get("confidences")
            if not isinstance(scores, dict) or not scores or not scores.keys() <= ACTIVITY_SAMPLE_SCORES:
                raise ValueError
            confidences = {key: _bounded_int(score, 0, 100) for key, score in scores.items()}
        elif "confidences" in event:
            raise ValueError
        event_id = _uuid(event["id"])
        battery = event["battery"]
        by_id.setdefault(event_id, PowerEvent(
            account_id=account_id,
            app_version=_app_version(event),
            event_id=event_id,
            session_id=_uuid(event["session"]),
            recorded_at=recorded_at,
            kind=kind,
            elapsed_ms=elapsed_ms,
            activity_elapsed_ms=activity_elapsed_ms,
            confidences=confidences,
            wifi_tag=wifi_tag,
            wifi_known=wifi_known,
            bt_tag=bt_tag,
            bt_type=bt_type,
            battery=_bounded_int(battery, 0, 100) if battery is not None else None,
            **{key: event[key] for key in flags | optional_flags},
        ))
    return by_id


def _store_location_batch(request, model, parse, response_key, save=None):
    device = _device(request)
    if device is None:
        return _error("unauthorized", 401)
    try:
        batch = parse(request, device.account_id)
    except (ValueError, OverflowError, UnreadablePostError, RecursionError):
        return _error("invalid_request", 400)
    with transaction.atomic():
        if _lock_device_account(device) is None:
            return _error("unauthorized", 401)
        if save is None:
            model.objects.bulk_create(batch.values(), ignore_conflicts=True)
        else:
            save(device.account_id, batch)
    return JsonResponse({response_key: [str(item_id) for item_id in batch]})


@csrf_exempt
@never_cache
@require_POST
def diary(request):
    return _store_location_batch(request, LocationDiaryPoint, _diary_points, "diary_ids")


@csrf_exempt
@never_cache
@require_POST
def measurements(request):
    return _store_location_batch(request, LocationMeasurement, _location_measurements, "measurement_ids")


@csrf_exempt
@never_cache
@require_POST
def rests(request):
    return _store_location_batch(request, LocationRest, _rest_phases, "rest_ids", save=_save_rest_phases)


@csrf_exempt
@never_cache
@require_POST
def diagnostics(request):
    return _store_location_batch(request, PowerEvent, _power_events, "event_ids")


@csrf_exempt
@never_cache
@require_POST
def sync_wifi_places(request):
    device = _device(request)
    if device is None:
        return _error("unauthorized", 401)
    try:
        payload = _json(request, max_bytes=WIFI_PLACES_JSON_BYTES)
        multi_ssid = payload.pop("multi_ssid", False)
        if type(multi_ssid) is not bool:
            raise ValueError
        if payload and payload.keys() != {"revision", "places"}:
            raise ValueError
        with transaction.atomic():
            account = _lock_device_account(device)
            if account is None:
                return _error("unauthorized", 401)
            if payload:
                revision, places, conflict = wifi_places.replace_places(
                    account, payload["revision"], payload["places"], multi_ssid=multi_ssid,
                )
            else:
                revision, places = wifi_places.read_places(account)
                conflict = False
    except (ValueError, UnreadablePostError, RecursionError):
        return _error("invalid_request", 400)
    if not multi_ssid:
        places = wifi_places.legacy_view(places)
    return JsonResponse({"revision": revision, "places": places, "conflict": conflict})


@csrf_exempt
@never_cache
@require_POST
def sync_vehicles(request):
    device = _device(request)
    if device is None:
        return _error("unauthorized", 401)
    try:
        payload = _json(request, max_bytes=40_000)
        if payload and payload.keys() != {"revision", "vehicles"}:
            raise ValueError
        with transaction.atomic():
            account = _lock_device_account(device)
            if account is None:
                return _error("unauthorized", 401)
            if payload:
                revision, rows, conflict = vehicles.replace_vehicles(
                    account, payload["revision"], payload["vehicles"],
                )
            else:
                revision, rows = vehicles.read_vehicles(account)
                conflict = False
    except (ValueError, UnreadablePostError, RecursionError):
        return _error("invalid_request", 400)
    return JsonResponse({"revision": revision, "vehicles": rows, "conflict": conflict})


def _write_data(request, *, delete):
    data = _json(request)
    expected_keys = {"date", "version", "request_id"}
    if not delete:
        expected_keys.update({"meal", "comment", "photo"})
    if data.keys() != expected_keys or not all(isinstance(value, str) for value in data.values()):
        raise ValueError
    day = date.fromisoformat(data["date"])
    if day.isoformat() != data["date"] or day > timezone.localdate():
        raise ValueError
    request_id = _uuid(data["request_id"])
    version = _uuid(data["version"], optional=not delete)
    photo = b""
    if not delete:
        if len(data["meal"]) > 2000 or len(data["comment"]) > 2000:
            raise ValueError
        data["meal"].encode("utf-8")
        data["comment"].encode("utf-8")
        if len(data["photo"]) > PHOTO_BASE64_LIMIT:
            raise ValueError
        photo = base64.b64decode(data["photo"], validate=True)
        if len(photo) > PHOTO_MAX_BYTES:
            raise ValueError
    digest = _digest("delete" if delete else "save", json.dumps(data, sort_keys=True))
    return data, request_id, day, version, photo, digest


def _write_reply(version):
    return JsonResponse({"ok": True, "version": str(version) if version else ""})


def _write(request, *, delete):
    device = _device(request)
    if device is None:
        return _error("unauthorized", 401)
    try:
        data, request_id, day, version, photo, digest = _write_data(request, delete=delete)
    except (ValueError, UnreadablePostError, RecursionError):
        return _error("invalid_request", 400)

    with transaction.atomic():
        account = _lock_device_account(device)
        if account is None:
            return _error("unauthorized", 401)
        prior = MobileWrite.objects.filter(device=device, request_id=request_id).first()
        if prior is not None:
            return _write_reply(prior.version) if prior.digest == digest else _error("request_conflict", 409)
        entry = LunchEntry.objects.filter(owner_id=account.user_id, date=day).first()
        if version != (entry.version if entry else None):
            return _error("version_conflict", 409)
        new_version = None
        if delete:
            entry.delete()
        else:
            if entry is None:
                entry = LunchEntry(owner_id=account.user_id)
            form = LunchEntryForm(data, instance=entry)
            if not form.is_valid():
                return _error("invalid_entry", 400)
            if photo != bytes(entry.photo or b""):
                try:
                    entry.photo = normalize_dish_photo(ContentFile(photo)) if photo else None
                except ValidationError:
                    return _error("invalid_photo", 400)
            if not form.save_if_valid():
                return _error("version_conflict", 409)
            new_version = entry.version
        MobileWrite.objects.create(device=device, request_id=request_id, digest=digest, version=new_version)
        return _write_reply(new_version)


@csrf_exempt
@never_cache
@require_POST
def save(request):
    return _write(request, delete=False)


@csrf_exempt
@never_cache
@require_POST
def delete(request):
    return _write(request, delete=True)
