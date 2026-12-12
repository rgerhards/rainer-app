"""Deferred GPS exports for workouts. Never put coordinates in the ordinary track index."""
from datetime import timedelta

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from .google import Error, HealthError, decrypt
from .models import ArchiveStream, ExerciseRoute
from .sync import current_connection
from .tcx import fetch_tcx, parse_tcx


def restart_exercise_history(connection):
    # Older archive entries contain only a one-way source key. Re-read exercise
    # windows to discover export IDs without losing the saved summaries.
    ArchiveStream.objects.filter(connection=connection, kind="exercise").update(
        fresh_until=None, history_before=None, window_start=None, window_end=None,
        window_backfill=False, encrypted_page_token=None, page_number=0, window_restarts=0,
        paused_backfill={}, encrypted_paused_backfill_token=None, last_error="",
        last_fresh_at=None, last_attempted_at=None,
    )
    ExerciseRoute.objects.filter(measurement__stream__connection=connection, pending=True).update(retry_at=None)


@sensitive_variables()
def enqueue_routes(records, points, cipher, *, authorized):
    withdrawn = [row.pk for row in records if points[row.source_key].payload.get("hasGps") is False]
    if withdrawn:
        ExerciseRoute.objects.filter(measurement_id__in=withdrawn).exclude(revision="").update(
            revision="", pending=False, last_error="", retry_at=None,
        )
    if not authorized:
        return
    candidates = {row.pk: points[row.source_key] for row in records if points[row.source_key].route_id}
    if not candidates:
        return
    existing = dict(ExerciseRoute.objects.filter(measurement_id__in=candidates).values_list(
        "measurement_id", "revision",
    ))
    # A new export replaces the last good copy only after successful validation.
    changed = [
        ExerciseRoute(
            measurement_id=pk, encrypted_identifier=cipher.encrypt(point.route_id.encode()),
            revision=point.route_revision,
        )
        for pk, point in candidates.items() if existing.get(pk) != point.route_revision
    ]
    ExerciseRoute.objects.bulk_create(
        changed, update_conflicts=True, unique_fields=["measurement"],
        update_fields=["encrypted_identifier", "revision", "pending", "retry_at", "last_error"],
    )


def due_routes(connection, limit, retry_blocked):
    if not connection.routes_authorized or limit <= 0:
        return []
    query = ExerciseRoute.objects.filter(
        measurement__stream__connection=connection, measurement__stream__kind="exercise", pending=True,
    )
    if not retry_blocked:
        query = query.filter(Q(retry_at=None) | Q(retry_at__lte=timezone.now()))
    return list(query.only("encrypted_identifier", "revision").order_by(
        F("retry_at").asc(nulls_first=True), "pk",
    )[:limit])


@sensitive_variables()
def download_route(connection, route, session, token, cipher, deadline):
    try:
        content = fetch_tcx(session, token, decrypt(cipher, route.encrypted_identifier), deadline)
        segments = parse_tcx(content)
        changes = {"pending": False, "last_error": "", "retry_at": None}
        if segments:
            changes["encrypted_tcx"] = cipher.encrypt(content)
            changes["file_revision"] = route.revision
    except HealthError as error:
        if error.kind in {Error.TOKEN, Error.NETWORK, Error.RATE_LIMIT, Error.LIMIT, Error.CONFIG}:
            raise
        # A missing or malformed export must not stop other training sessions.
        changes = {"last_error": error.kind, "retry_at": timezone.now() + timedelta(days=1)}
    with transaction.atomic():
        current = current_connection(connection)
        if current is None or not current.routes_authorized:
            return False
        return bool(ExerciseRoute.objects.filter(
            pk=route.pk, measurement__stream__connection=current, revision=route.revision,
        ).update(**changes))
