import os
import time
from collections import deque
from datetime import date, timedelta

import requests
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from .archive_api import STREAMS, archive_key, parse_point, request_page
from .google import GOOGLE_USER_ID, SYNC_SECONDS, Error, HealthError, decrypt
from .models import ArchiveMeasurement, ArchiveStream
from .sync import current_connection, store_weights

PAGE_BUDGET = 26
WINDOW_PAGE_LIMIT = 250
WINDOW_RESTART_LIMIT = 3
BLOCKED_ERRORS = {Error.PAGE_BLOCKED, Error.WINDOW_SIZE}
REFRESH_INTERVAL = timedelta(hours=4)
FIRST_SUPPORTED_DAY = date(2009, 1, 1)
ACCESS_CHANGED = "Der Abruf wurde abgebrochen, weil sich der Zugang geändert hat."


def archive_start():
    try:
        day = date.fromisoformat(os.environ.get("GOOGLE_HEALTH_ARCHIVE_START", FIRST_SUPPORTED_DAY.isoformat()))
        if not FIRST_SUPPORTED_DAY <= day <= timezone.now().date():
            raise ValueError
        return day
    except ValueError:
        raise HealthError(Error.CONFIG) from None


def next_window(stream, spec, first_day, now):
    if stream.last_error in BLOCKED_ERRORS:
        return None
    if stream.window_start is not None:
        return stream.window_start, stream.window_end, stream.window_backfill

    next_day = now.date() + timedelta(days=1)
    span = timedelta(days=spec.days)
    overlap = timedelta(days=min(7, spec.days - 1))
    if stream.fresh_until is None:
        return max(first_day, next_day - overlap), next_day, False
    has_history = stream.history_before > first_day
    if has_history and stream.prefer_history:
        return max(first_day, stream.history_before - span), stream.history_before, True
    if stream.fresh_until < next_day or now - stream.last_fresh_at >= REFRESH_INTERVAL:
        start = max(first_day, stream.fresh_until - overlap)
        return start, min(next_day, start + span), False
    if has_history:
        return max(first_day, stream.history_before - span), stream.history_before, True
    return None


@sensitive_variables()
@transaction.atomic
def ready_streams(connection, refresh_token, retry_blocked):
    current = current_connection(connection)
    if current is None:
        return None
    current.encrypted_refresh_token = refresh_token
    current.save(update_fields=["encrypted_refresh_token"])
    ArchiveStream.objects.bulk_create(
        [ArchiveStream(connection=current, kind=kind) for kind in STREAMS], ignore_conflicts=True,
    )
    streams = ArchiveStream.objects.filter(connection=current, kind__in=STREAMS)
    if retry_blocked:
        streams.filter(last_error__in=BLOCKED_ERRORS).update(
            last_error="", page_number=0, window_restarts=0, encrypted_page_token=None, last_attempted_at=None,
        )
    return deque(streams.order_by(F("last_attempted_at").asc(nulls_first=True), "pk"))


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
        ArchiveMeasurement.objects.bulk_create(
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
        stream.prefer_history = not backfill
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
    if error.kind in {Error.PAGE_TOKEN, Error.WINDOW_SIZE}:
        start, end, backfill = window
        stream.window_start, stream.window_end, stream.window_backfill = window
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
    processed = 0
    error = None
    missed_budget = False
    with requests.Session() as session:
        access_token, refresh_token = client.refresh_access(session, connection.encrypted_refresh_token)
        streams = ready_streams(connection, refresh_token, retry_blocked)
        if streams is None:
            return False, ACCESS_CHANGED
        blocked = next((Error(stream.last_error) for stream in streams if stream.last_error in BLOCKED_ERRORS), None)
        for _ in range(PAGE_BUDGET):
            if not streams:
                break
            if time.monotonic() >= deadline:
                missed_budget = True
                break
            stream = streams.popleft()
            spec = STREAMS[stream.kind]
            window = next_window(stream, spec, first_day, timezone.now())
            if window is None:
                continue
            start, end, _ = window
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
                streams.append(stream)

    if not processed and missed_budget and error is None:
        error = HealthError(Error.LIMIT)
    if error is None and blocked:
        error = HealthError(blocked)
    if not finish(connection, processed, error):
        return False, ACCESS_CHANGED
    if error:
        return False, str(error)
    return True, "Archivabruf verarbeitet. Den Fortschritt je Datentyp findest du im Gesundheitsarchiv."
