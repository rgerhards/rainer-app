import os
import time
from collections import deque
from datetime import date, datetime, time as wall_time, timedelta
from zoneinfo import ZoneInfo

import requests
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from .archive_api import STREAMS, archive_key, parse_point, request_page
from .exercise_routes import download_route, due_routes, enqueue_routes
from .google import GOOGLE_USER_ID, SYNC_SECONDS, Error, HealthError, decrypt
from .models import ArchiveMeasurement, ArchiveStream
from .sync import current_connection, store_weights

PAGE_BUDGET = 26
ROUTE_BUDGET = 4
WINDOW_PAGE_LIMIT = 250
WINDOW_RESTART_LIMIT = 3
BLOCKED_ERRORS = {Error.PAGE_BLOCKED, Error.WINDOW_SIZE}
FIRST_SUPPORTED_DAY = date(2009, 1, 1)
ACCESS_CHANGED = "Der Abruf wurde abgebrochen, weil sich der Zugang geändert hat."
BERLIN = ZoneInfo("Europe/Berlin")
FIRST_HOURLY_REFRESH = 8
LAST_HOURLY_REFRESH = 22


def archive_start():
    try:
        day = date.fromisoformat(os.environ.get("GOOGLE_HEALTH_ARCHIVE_START", FIRST_SUPPORTED_DAY.isoformat()))
        if not FIRST_SUPPORTED_DAY <= day <= timezone.now().date():
            raise ValueError
        return day
    except ValueError:
        raise HealthError(Error.CONFIG) from None


def morning_cutoff(now):
    berlin_now = now.astimezone(BERLIN)
    day = berlin_now.date()
    if berlin_now.time() < wall_time(7, 30):
        day -= timedelta(days=1)
    while day.weekday() > 4:
        day -= timedelta(days=1)
    return datetime.combine(day, wall_time(7, 30), BERLIN)


def fresh_cutoff(now):
    berlin_now = now.astimezone(BERLIN)
    day = berlin_now.date()
    hour = min(berlin_now.hour, LAST_HOURLY_REFRESH)
    if hour < FIRST_HOURLY_REFRESH:
        day -= timedelta(days=1)
        hour = LAST_HOURLY_REFRESH
    return max(datetime.combine(day, wall_time(hour), BERLIN), morning_cutoff(now))


def fresh_target(now):
    return fresh_cutoff(now).date() + timedelta(days=1)


def refresh_due(fresh_until, last_fresh_at, now):
    return (
        fresh_until is None or fresh_until < fresh_target(now) or last_fresh_at is None
        or last_fresh_at < fresh_cutoff(now)
    )


def fresh_checkpoint(owner):
    """Return pending fresh checkpoints without reading encrypted data."""
    now = timezone.now()
    streams = {
        row[0]: row[1:] for row in ArchiveStream.objects.filter(
            connection__owner=owner, connection__archive_authorized=True, kind__in=STREAMS,
        ).values_list(
            "kind", "fresh_until", "last_fresh_at", "window_backfill", "window_start", "window_end", "page_number",
        )
    }
    pending = []
    for kind in STREAMS:
        fresh_until, last_fresh_at, historical, start, end, page = streams.get(
            kind, (None, None, False, None, None, 0),
        )
        if refresh_due(fresh_until, last_fresh_at, now) or (start and not historical):
            pending.append((kind, fresh_until, None if historical else (start, end, page)))
    return pending


def next_window(stream, spec, first_day, now, *, historical=False):
    if stream.last_error in BLOCKED_ERRORS:
        return None
    if stream.window_start is not None:
        return stream.window_start, stream.window_end, stream.window_backfill

    span = timedelta(days=spec.days)
    overlap = timedelta(days=min(7, spec.days - 1))
    if historical:
        if stream.history_before is not None and stream.history_before > first_day:
            return max(first_day, stream.history_before - span), stream.history_before, True
        return None
    if stream.fresh_until is None:
        next_day = now.date() + timedelta(days=1)
        return max(first_day, next_day - overlap), next_day, False
    if refresh_due(stream.fresh_until, stream.last_fresh_at, now):
        start = max(first_day, stream.fresh_until - overlap)
        return start, min(fresh_target(now), start + span), False
    return None


WINDOW_FIELDS = (
    "window_start", "window_end", "window_backfill", "encrypted_page_token", "page_number", "window_restarts",
    "last_error", "paused_backfill", "encrypted_paused_backfill_token",
)


@sensitive_variables()
@transaction.atomic
def switch_to_fresh(connection, streams):
    if current_connection(connection) is None:
        return False
    for stream in streams:
        if not stream.window_backfill:
            continue
        stream.paused_backfill = {
            "start": stream.window_start.isoformat(),
            "end": stream.window_end.isoformat(),
            "page_number": stream.page_number,
            "restarts": stream.window_restarts,
            "error": stream.last_error,
        }
        stream.encrypted_paused_backfill_token = stream.encrypted_page_token
        stream.window_start = stream.window_end = stream.encrypted_page_token = None
        stream.window_backfill = False
        stream.page_number = stream.window_restarts = 0
        stream.last_error = ""
        stream.save(update_fields=WINDOW_FIELDS)
    return True


@sensitive_variables()
@transaction.atomic
def switch_to_history(connection, streams):
    if current_connection(connection) is None:
        return False
    for stream in streams:
        paused = stream.paused_backfill
        if not paused:
            continue
        stream.window_start = date.fromisoformat(paused["start"])
        stream.window_end = date.fromisoformat(paused["end"])
        stream.window_backfill = True
        stream.page_number = paused["page_number"]
        stream.window_restarts = paused["restarts"]
        stream.last_error = paused["error"]
        stream.encrypted_page_token = stream.encrypted_paused_backfill_token
        stream.paused_backfill = {}
        stream.encrypted_paused_backfill_token = None
        stream.save(update_fields=WINDOW_FIELDS)
    return True


@sensitive_variables()
@transaction.atomic
def ready_streams(connection, retry_blocked):
    current = current_connection(connection)
    if current is None:
        return None
    ArchiveStream.objects.bulk_create(
        [ArchiveStream(connection=current, kind=kind) for kind in STREAMS], ignore_conflicts=True,
    )
    streams = ArchiveStream.objects.filter(connection=current, kind__in=STREAMS)
    if retry_blocked:
        streams.filter(last_error__in=BLOCKED_ERRORS).update(
            last_error="", page_number=0, window_restarts=0, encrypted_page_token=None, last_attempted_at=None,
        )
        for stream in streams.filter(paused_backfill__error__in=BLOCKED_ERRORS):
            stream.paused_backfill.update(error="", page_number=0, restarts=0)
            stream.encrypted_paused_backfill_token = None
            stream.save(update_fields=["paused_backfill", "encrypted_paused_backfill_token"])
    return deque(streams.order_by(F("last_attempted_at").asc(nulls_first=True), "pk"))


@sensitive_variables()
@transaction.atomic
def save_refresh_token(connection, refresh_token):
    current = current_connection(connection)
    if current is None:
        return False
    current.encrypted_refresh_token = refresh_token
    current.save(update_fields=["encrypted_refresh_token"])
    return True


@sensitive_variables()
@transaction.atomic
def save_page(connection, stream, spec, window, points, next_token, cipher, index_secret):
    current = current_connection(connection)
    if current is None:
        return False
    now = timezone.now()
    start, end, backfill = window
    if spec.key == "weight":
        if points:
            store_weights(current, points.values(), cipher)
    else:
        records = ArchiveMeasurement.objects.bulk_create(
            [
                ArchiveMeasurement(
                    stream=stream, source_key=point.key,
                    day_key=archive_key(index_secret, "day", point.day.isoformat()),
                    encrypted_payload=point.encrypt(cipher),
                )
                for point in points.values()
            ],
            batch_size=500, update_conflicts=True,
            unique_fields=["stream", "source_key"], update_fields=["day_key", "encrypted_payload"],
        )
        if spec.mode == "exercise":
            enqueue_routes(records, points, cipher, authorized=current.routes_authorized)
    stream.encrypted_page_token = cipher.encrypt(next_token.encode()) if next_token else None
    stream.last_attempted_at = now
    stream.last_error = ""
    if next_token:
        stream.window_start, stream.window_end, stream.window_backfill = window
        stream.page_number += 1
    else:
        stream.window_start = stream.window_end = None
        stream.window_backfill = False
        stream.page_number = 0
        stream.window_restarts = 0
        stream.last_succeeded_at = now
        if backfill:
            stream.history_before = start
        else:
            if stream.fresh_until is None:
                stream.history_before = start
            stream.fresh_until = end
            stream.last_fresh_at = now
    stream.save()
    return True


@sensitive_variables()
@transaction.atomic
def save_failure(connection, stream, window, error):
    if current_connection(connection) is None:
        return False
    stream.last_attempted_at = timezone.now()
    stream.last_error = error.kind
    stream.window_start, stream.window_end, stream.window_backfill = window
    if error.kind in {Error.PAGE_TOKEN, Error.WINDOW_SIZE}:
        start, end, backfill = window
        stream.window_restarts += 1
        span = (end - start).days
        if span > 1 and (error.kind == Error.WINDOW_SIZE or stream.window_restarts >= 2):
            shorter = timedelta(days=span // 2)
            if backfill or stream.fresh_until is None:
                start = end - shorter
            else:
                start = max(start, min(stream.fresh_until, end - timedelta(days=1)))
                end = min(end, start + shorter)
            stream.window_start, stream.window_end, stream.window_backfill = start, end, backfill
            stream.window_restarts = 0
            stream.last_error = Error.PAGE_TOKEN
        elif error.kind == Error.WINDOW_SIZE or stream.window_restarts >= WINDOW_RESTART_LIMIT:
            if error.kind == Error.PAGE_TOKEN:
                stream.last_error = Error.PAGE_BLOCKED
            stream.save()
            return True
        # Re-read the same window using idempotent upserts if Google's cursor expires.
        stream.encrypted_page_token = None
        stream.page_number = 0
    stream.save()
    return True


@sensitive_variables()
@transaction.atomic
def finish(connection, any_pages, error):
    current = current_connection(connection)
    if current is None:
        return False
    current.sync_id = None
    current.last_error = error.kind if error else ""
    if any_pages:
        current.last_succeeded_at = timezone.now()
    if error and error.kind == Error.RATE_LIMIT:
        current.retry_at = timezone.now() + timedelta(seconds=max(60, min(error.retry_after, 3600)))
    else:
        current.retry_at = None
    current.save(update_fields=["sync_id", "last_error", "last_succeeded_at", "retry_at"])
    return True


@sensitive_variables()
def synchronize_archive(connection, client, retry_blocked=False):
    first_day = archive_start()
    google_id = decrypt(client.cipher, connection.encrypted_google_user_id)
    if not GOOGLE_USER_ID.fullmatch(google_id) or not connection.encrypted_archive_key:
        raise HealthError(Error.CONFIG)
    index_secret = decrypt(client.cipher, connection.encrypted_archive_key)
    deadline = time.monotonic() + SYNC_SECONDS
    run_at = timezone.now()
    processed = 0
    attempts = 0
    error = None
    missed_budget = False
    with requests.Session() as session:
        access_token = None
        streams = ready_streams(connection, retry_blocked)
        if streams is None or not switch_to_fresh(connection, streams):
            return False, ACCESS_CHANGED
        pending = deque(streams)
        historical = False
        route_attempts = 0
        while attempts < PAGE_BUDGET:
            if time.monotonic() >= deadline:
                missed_budget = True
                break
            if not pending and not error and not route_attempts:
                # Only spend requests on GPS after current measurements. If no
                # exports were due, look again after the first historical pass.
                routes = due_routes(connection, min(ROUTE_BUDGET, PAGE_BUDGET - attempts), retry_blocked)
                if routes and access_token is None:
                    access_token, refresh_token = client.refresh_access(session, connection.encrypted_refresh_token)
                    if not save_refresh_token(connection, refresh_token):
                        return False, ACCESS_CHANGED
                for route in routes:
                    attempts += 1
                    route_attempts += 1
                    try:
                        if not download_route(connection, route, session, access_token, client.cipher, deadline):
                            return False, ACCESS_CHANGED
                    except HealthError as failure:
                        if failure.kind == Error.LIMIT:
                            missed_budget = True
                        else:
                            error = failure
                        break
                    processed += 1
                if attempts >= PAGE_BUDGET or error or missed_budget:
                    break
            if not pending:
                if historical or error:
                    break
                # Every stream completed its fresh window as of run_at. Its checkpoint,
                # rather than the command exit code or presence of pages, opens history.
                if not switch_to_history(connection, streams):
                    return False, ACCESS_CHANGED
                pending = deque(streams)
                historical = True
            if not pending:
                break
            stream = pending.popleft()
            spec = STREAMS[stream.kind]
            if stream.last_error in BLOCKED_ERRORS:
                error = error or HealthError(Error(stream.last_error))
                continue
            window = next_window(stream, spec, first_day, run_at, historical=historical)
            if window is None:
                continue
            if access_token is None:
                access_token, refresh_token = client.refresh_access(session, connection.encrypted_refresh_token)
                if not save_refresh_token(connection, refresh_token):
                    return False, ACCESS_CHANGED
            start, end, _ = window
            attempts += 1
            try:
                page_token = decrypt(client.cipher, stream.encrypted_page_token) if stream.encrypted_page_token else ""
                raw, next_token = request_page(session, access_token, google_id, spec, start, end, page_token, deadline)
                if next_token and stream.page_number + 1 >= WINDOW_PAGE_LIMIT:
                    raise HealthError(Error.WINDOW_SIZE)
                points = {}
                for data in raw:
                    point = parse_point(index_secret, google_id, spec, data, start, end)
                    if point is None:
                        continue
                    key = point.source_key if spec.key == "weight" else point.key
                    if points.get(key, point) != point:
                        raise HealthError(Error.RESPONSE)
                    points[key] = point
                if not save_page(connection, stream, spec, window, points, next_token, client.cipher, index_secret):
                    return False, ACCESS_CHANGED
            except HealthError as failure:
                if failure.kind == Error.LIMIT:
                    missed_budget = True
                    break
                if not save_failure(connection, stream, window, failure):
                    return False, ACCESS_CHANGED
                error = error or (
                    HealthError(Error(stream.last_error)) if stream.last_error in BLOCKED_ERRORS else failure
                )
                if failure.kind in {Error.TOKEN, Error.NOT_LINKED, Error.NETWORK, Error.RATE_LIMIT}:
                    error = failure
                    break
            else:
                processed += 1
                pending.append(stream)

    if not processed and missed_budget and error is None:
        error = HealthError(Error.LIMIT)
    if error is None:
        blocked = next((
            stream.last_error for stream in streams if stream.last_error in BLOCKED_ERRORS
        ), None)
        if blocked:
            error = HealthError(Error(blocked))
    if not finish(connection, processed, error):
        return False, ACCESS_CHANGED
    if error:
        return False, str(error)
    return True, "Archivabruf verarbeitet. Den Fortschritt je Datentyp findest du im Gesundheitsarchiv."
