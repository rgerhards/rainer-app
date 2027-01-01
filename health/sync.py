from datetime import timedelta
from uuid import uuid4

from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from .google import Client, Error, HealthError, WeightPoint, fetch_weights
from .models import GoogleHealthConnection, WeightMeasurement
from .weight_capture import export_due_weight, reconcile_imported_weights

SYNC_LEASE = timedelta(minutes=2)


@transaction.atomic
def start(owner, *, archive_only=False):
    connections = GoogleHealthConnection.objects.select_for_update().filter(owner=owner)
    if archive_only:
        connections = connections.filter(archive_authorized=True)
    connection = connections.first()
    if connection is None:
        return None
    now = timezone.now()
    if connection.retry_at and connection.retry_at > now:
        return None
    if connection.sync_id and connection.last_started_at > now - SYNC_LEASE:
        return None
    connection.sync_id = uuid4()
    connection.last_started_at = now
    connection.last_error = ""
    connection.save(update_fields=["sync_id", "last_started_at", "last_error"])
    return connection


def current_connection(connection):
    return GoogleHealthConnection.objects.select_for_update().filter(
        pk=connection.pk, owner_id=connection.owner_id, sync_id=connection.sync_id,
        owner__is_active=True,
    ).first()


@sensitive_variables()
def store_weights(current, weights, cipher, *, mark_missing=False):
    previous = {record.source_key: record for record in WeightMeasurement.objects.filter(connection=current)}
    fetched = {weight.source_key: weight for weight in weights}
    reconcile_imported_weights(current, fetched.values(), cipher)
    snapshot = list(fetched.values())
    snapshot.extend(
        WeightPoint.from_record(record, cipher) for key, record in previous.items() if key not in fetched
    )
    snapshot.sort(key=lambda weight: (weight.measured_at, weight.source_key), reverse=True)
    imported = []
    reordered = []
    for position, weight in enumerate(snapshot):
        if weight.source_key in fetched:
            imported.append(WeightMeasurement(
                connection=current, source_key=weight.source_key, encrypted_payload=weight.encrypt(cipher),
                position=position, missing_once=False,
            ))
        else:
            record = previous[weight.source_key]
            missing = mark_missing or record.missing_once
            if record.position != position or record.missing_once != missing:
                record.position = position
                record.missing_once = missing
                reordered.append(record)
    WeightMeasurement.objects.bulk_create(
        imported, batch_size=500, update_conflicts=True,
        unique_fields=["connection", "source_key"], update_fields=["encrypted_payload", "position", "missing_once"],
    )
    WeightMeasurement.objects.bulk_update(reordered, ["position", "missing_once"], batch_size=500)


@sensitive_variables()
@transaction.atomic
def complete(connection, weights, refresh_token, cipher):
    current = current_connection(connection)
    if current is None:
        return False
    store_weights(current, weights, cipher, mark_missing=True)
    current.encrypted_refresh_token = refresh_token
    current.sync_id = None
    current.last_succeeded_at = timezone.now()
    current.last_count = len(weights)
    current.retry_at = None
    current.save(update_fields=["encrypted_refresh_token", "sync_id", "last_succeeded_at", "last_count", "retry_at"])
    return True


@sensitive_variables()
def synchronize(owner, *, retry_blocked=False, archive_only=False):
    export_due_weight(owner)
    connection = start(owner, archive_only=archive_only)
    if connection is None:
        if archive_only:
            return False, "Es besteht keine Archivfreigabe, ein Abruf läuft bereits oder Google bittet um eine Pause."
        return False, "Es besteht keine Verbindung, ein Abruf läuft bereits oder Google bittet um eine Pause."
    try:
        client = Client.from_env(legacy=not connection.archive_authorized)
        if connection.archive_authorized:
            from .archive_sync import synchronize_archive

            return synchronize_archive(connection, client, retry_blocked=retry_blocked)
        weights, refresh_token = fetch_weights(connection, client)
        if not complete(connection, weights, refresh_token, client.cipher):
            return False, "Der Abruf wurde abgebrochen, weil sich der Zugang geändert hat."
    except HealthError as error:
        pause = max(60, min(error.retry_after, 3600))
        retry_at = timezone.now() + timedelta(seconds=pause) if error.kind == Error.RATE_LIMIT else None
        GoogleHealthConnection.objects.filter(pk=connection.pk, sync_id=connection.sync_id).update(
            last_error=error.kind, sync_id=None, retry_at=retry_at,
        )
        return False, str(error)
    return True, "Gewichtsmessungen wurden abgeglichen."
