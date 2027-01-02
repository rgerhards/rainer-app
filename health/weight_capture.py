import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import requests
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from accounts.models import Account

from .google import (
    CAPTURE_NOTE_PREFIX, GOOGLE_USER_ID, Client, Error, HealthError, WeightPoint,
    data_cipher, decrypt, get_json, google_weight_source_key, parse_weight,
)
from .models import CapturedWeight, GoogleHealthConnection, WeightMeasurement, WeightTareSettings

State = CapturedWeight.ExportState
WEIGHT_UNIT = Decimal("0.000001")
RECONCILE_DELAY = timedelta(hours=1)
RECONCILE_PAGES = 3


def get_tare(owner):
    settings = WeightTareSettings.objects.filter(owner=owner).values("tare_grams", "tare_version").first()
    return settings if settings is not None else {"tare_grams": WeightTareSettings.DEFAULT_GRAMS, "tare_version": 0}


@transaction.atomic
def set_tare(owner, *, tare_grams, tare_version, device=None):
    if (
        type(tare_grams) is not int or not 0 <= tare_grams <= WeightTareSettings.MAX_GRAMS
        or type(tare_version) is not int or tare_version < 0
    ):
        raise ValidationError("Ungültige Tara oder Versionsnummer.", code="invalid_tare")

    # Lock the account also for the first update, when no settings row exists yet.
    # Device revocation and account settings changes use this same lock.
    if device is None:
        account = Account.objects.select_for_update(of=("self",)).filter(
            user=owner, user__is_active=True, emergency=False,
        ).only("user_id", "module_keys").first()
    else:
        from lunch.mobile import _lock_device_account

        account = _lock_device_account(device)
    if account is None or account.user_id != owner.pk or "health" not in account.module_keys:
        raise ValidationError("Der Zugriff auf die Tara-Einstellung ist nicht mehr autorisiert.", code="unauthorized")

    current = get_tare(owner)
    if tare_version != current["tare_version"]:
        raise ValidationError("Die Tara wurde inzwischen geändert.", code="conflict")
    updated = {"tare_grams": tare_grams, "tare_version": tare_version + 1}
    WeightTareSettings.objects.update_or_create(owner=owner, defaults=updated)
    return updated


@sensitive_variables()
def capture_weight(owner, *, kilograms, measured_at, client_id, device=None):
    if not isinstance(kilograms, Decimal) or not kilograms.is_finite() or not 0 < kilograms <= 1000:
        raise ValidationError("Bitte gib ein Gewicht zwischen 0 und 1000 kg ein.", code="invalid_weight")
    if kilograms.quantize(WEIGHT_UNIT) != kilograms:
        raise ValidationError("Das Gewicht hat zu viele Nachkommastellen.", code="invalid_weight")
    if not isinstance(measured_at, datetime) or timezone.is_naive(measured_at):
        raise ValidationError("Bitte gib eine gültige Messzeit ein.", code="invalid_time")
    try:
        measured_at.astimezone(UTC)
    except OverflowError:
        raise ValidationError("Bitte gib eine gültige Messzeit ein.", code="invalid_time") from None
    if not isinstance(client_id, UUID):
        raise ValidationError("Ungültige Kennung für die Messung.", code="invalid_client_id")

    weight = save_weight(owner, kilograms.quantize(WEIGHT_UNIT), measured_at, client_id, device)
    if weight.export_connection_id and weight.export_state == State.PENDING:
        export_weight(weight.pk, weight.export_connection_id)
        weight.refresh_from_db()
    return weight


@sensitive_variables()
@transaction.atomic
def save_weight(owner, kilograms, measured_at, client_id, device):
    if device is not None:
        from lunch.mobile import _lock_device_account

        account = _lock_device_account(device)
        if account is None or account.user_id != owner.pk or "health" not in account.module_keys:
            raise ValidationError("Das Gerät ist nicht mehr autorisiert.", code="unauthorized")
    connection = GoogleHealthConnection.objects.select_for_update().filter(
        owner=owner, weight_write_authorized=True,
    ).first()
    point = WeightPoint("", measured_at, kilograms)
    record, created = CapturedWeight.objects.get_or_create(
        owner=owner, client_id=client_id,
        defaults={"encrypted_payload": point.encrypt(data_cipher()), "export_connection": connection},
    )
    if not created:
        previous = WeightPoint.from_record(record, data_cipher())
        if not matches_capture(previous, point):
            raise ValidationError("Diese Messung wurde bereits mit anderen Werten gespeichert.", code="conflict")
    return record


@sensitive_variables()
def weight_observations(owner):
    captured = list(CapturedWeight.objects.filter(owner=owner))
    imported = list(WeightMeasurement.objects.filter(connection__owner=owner))
    if not captured and not imported:
        return []
    cipher = data_cipher()
    exported_keys = {
        (record.export_connection_id, record.google_source_key) for record in captured if record.google_source_key
    }
    observations = [
        (WeightPoint.from_record(record, cipher), record.missing_once)
        for record in imported if (record.connection_id, record.source_key) not in exported_keys
    ]
    observations.extend(
        (replace(WeightPoint.from_record(record, cipher), export_label=export_label(record)), False)
        for record in captured
    )
    return sorted(observations, key=lambda row: (row[0].measured_at.astimezone(UTC), row[0].source_key), reverse=True)


@sensitive_variables()
def latest_weight(owner):
    observations = weight_observations(owner)
    return observations[0][0] if observations else None


def export_label(record):
    if record.exported:
        return "An Google Health übertragen"
    if record.export_state == State.UNCERTAIN:
        return "Übertragung an Google Health unbestätigt"
    if record.export_connection_id:
        return "Übertragung an Google Health ausstehend"
    return "In der App gespeichert"


def export_due_weight(owner):
    ready = CapturedWeight.objects.filter(
        owner=owner, export_connection__weight_write_authorized=True,
        export_state__in=[State.PENDING, State.UNCERTAIN],
    ).filter(Q(retry_at__isnull=True) | Q(retry_at__lte=timezone.now()))
    row = ready.order_by("retry_at", "pk").values_list("pk", "export_connection_id").first()
    if row:
        export_weight(*row)


@transaction.atomic
def reserve_export(record_id, connection_id):
    from .sync import SYNC_LEASE

    connection = GoogleHealthConnection.objects.select_for_update(of=("self",)).filter(
        pk=connection_id, owner__is_active=True, weight_write_authorized=True,
    ).first()
    if connection is None or (
        connection.sync_id and connection.last_started_at > timezone.now() - SYNC_LEASE
    ):
        return None
    record = CapturedWeight.objects.select_for_update().filter(pk=record_id, export_connection=connection).first()
    now = timezone.now()
    if record is None or record.exported or (record.retry_at and record.retry_at > now):
        return None
    send = record.export_state == State.PENDING
    # Persist the uncertain state before contacting Google. A process crash after a
    # successful POST must never lead to a second POST for this record.
    record.export_state = State.UNCERTAIN
    record.retry_at = now + RECONCILE_DELAY
    record.save(update_fields=["export_state", "retry_at"])
    return send


@sensitive_variables()
def export_weight(record_id, connection_id):
    send = reserve_export(record_id, connection_id)
    if send is not None:
        process_export(record_id, connection_id, send=send)


@sensitive_variables()
@transaction.atomic
def process_export(record_id, connection_id, *, send):
    from .sync import SYNC_LEASE

    connection = GoogleHealthConnection.objects.select_for_update().filter(pk=connection_id).first()
    if connection is None:
        return
    record = CapturedWeight.objects.select_for_update().filter(pk=record_id, export_connection=connection).first()
    if record is None or record.exported:
        return
    dispatched = False
    try:
        if (
            not connection.weight_write_authorized
            or not GoogleHealthConnection.objects.filter(pk=connection.pk, owner__is_active=True).exists()
            or (connection.sync_id and connection.last_started_at > timezone.now() - SYNC_LEASE)
        ):
            raise HealthError(Error.ACCESS)
        client = Client.from_env()
        point = WeightPoint.from_record(record, client.cipher)
        google_id = decrypt(client.cipher, connection.encrypted_google_user_id)
        if not GOOGLE_USER_ID.fullmatch(google_id):
            raise HealthError(Error.CONFIG)
        resource = f"users/{google_id}/dataTypes/weight/dataPoints"
        with requests.Session() as session:
            token, refreshed = client.refresh_access(session, connection.encrypted_refresh_token)
            connection.encrypted_refresh_token = refreshed
            connection.save(update_fields=["encrypted_refresh_token"])
            if send:
                body = create_payload(point, record.pk)
                dispatched = True
                source_key = create_google_weight(session, token, resource, google_id, body)
            else:
                # This connection is locked until the lookup and assignment finish.
                others = CapturedWeight.objects.filter(export_connection=connection).exclude(pk=record.pk)
                ambiguous = any(
                    matches_capture(WeightPoint.from_record(other, client.cipher), point)
                    for other in others.filter(export_state=State.UNCERTAIN)
                )
                source_key = find_google_weight(
                    session, token, resource, google_id, point, record.pk, allow_untagged=not ambiguous,
                )
                if source_key and others.filter(google_source_key=source_key).exists():
                    return
        if source_key:
            mark_exported(record, source_key)
    except HealthError as error:
        if send and (not dispatched or error.kind in {Error.TOKEN, Error.ACCESS, Error.RATE_LIMIT, Error.NOT_LINKED}):
            record.export_state = State.PENDING
            record.retry_at = timezone.now() + timedelta(seconds=max(60, min(error.retry_after, 3600)))
            record.save(update_fields=["export_state", "retry_at"])


@sensitive_variables()
def create_payload(point, capture_id):
    measured_at = point.measured_at
    return {
        "weight": {
            "sampleTime": {
                "physicalTime": measured_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
                "utcOffset": f"{int(measured_at.utcoffset().total_seconds())}s",
            },
            "weightGrams": float(point.kilograms * 1000),
            "notes": f"{CAPTURE_NOTE_PREFIX}{capture_id}",
        },
    }


@sensitive_variables()
def create_google_weight(session, token, resource, google_id, body):
    operation = get_json(session, token, resource, body=body)
    response = operation.get("response")
    name = response.get("name") if isinstance(response, dict) else None
    if operation.get("done") is not True or not isinstance(name, str):
        raise HealthError(Error.RESPONSE)
    return google_weight_source_key(google_id, name)


@sensitive_variables()
def find_google_weight(session, token, resource, google_id, point, capture_id, *, allow_untagged=True):
    instant = point.measured_at.astimezone(UTC)
    start = instant.replace(microsecond=0)
    field = "weight.sample_time.physical_time"
    time_filter = f'{field} >= "{start.isoformat()}"'
    if start < datetime.max.replace(tzinfo=UTC, microsecond=0):
        end = start + timedelta(seconds=1)
        time_filter += f' AND {field} < "{end.isoformat()}"'
    params = {
        "filter": time_filter,
        "pageSize": 1000,
        "dataSourceFamily": f"users/{google_id}/dataSourceFamilies/self-sources",
    }
    seen_tokens = set()
    tagged = set()
    untagged = set()
    for _ in range(RECONCILE_PAGES):
        page = get_json(session, token, resource, params=params)
        raw_points, next_token = page.get("dataPoints", []), page.get("nextPageToken", "")
        if not isinstance(raw_points, list) or not isinstance(next_token, str):
            raise HealthError(Error.RESPONSE)
        for raw_point in raw_points:
            fetched = parse_weight(google_id, raw_point)
            if not matches_capture(fetched, point):
                continue
            # parse_weight normalizes to microseconds and millionths of a kg.
            # Do not let truncation or rounding turn a near miss into a match.
            weight = raw_point["weight"]
            if weight["weightGrams"] != point.kilograms * 1000 or re.search(
                r"[.,][0-9]{6}[0-9]*[1-9]", weight["sampleTime"]["physicalTime"],
            ):
                continue
            if fetched.capture_id == capture_id:
                tagged.add(fetched.source_key)
            elif allow_untagged and raw_point.get("name") and weight.get("notes") in (None, ""):
                # Only the self-sources query establishes app provenance. An
                # ordinary archive import can also include another scale.
                untagged.add(fetched.source_key)
        if not next_token:
            candidates = tagged or untagged
            return next(iter(candidates)) if len(candidates) == 1 else ""
        if next_token in seen_tokens:
            return ""
        seen_tokens.add(next_token)
        params = {**params, "pageToken": next_token}
    return ""


@sensitive_variables()
def matches_capture(fetched, saved):
    return (
        fetched.measured_at.astimezone(UTC) == saved.measured_at.astimezone(UTC)
        and fetched.kilograms == saved.kilograms
    )


def mark_exported(record, source_key):
    record.export_state = State.EXPORTED
    record.retry_at = None
    record.google_source_key = source_key
    record.save(update_fields=["export_state", "retry_at", "google_source_key"])


@sensitive_variables()
def reconcile_imported_weights(connection, weights, cipher):
    tagged = {point.capture_id: point for point in weights if point.capture_id is not None}
    for record in CapturedWeight.objects.filter(owner_id=connection.owner_id, pk__in=tagged):
        point = tagged[record.pk]
        if matches_capture(point, WeightPoint.from_record(record, cipher)):
            if record.export_connection_id != connection.pk:
                record.export_connection = connection
                record.save(update_fields=["export_connection"])
            mark_exported(record, point.source_key)
