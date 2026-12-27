"""Day-map geometry from locally archived workout routes."""
import json
from datetime import date, timedelta
from itertools import islice

from cryptography.fernet import InvalidToken
from django.apps import apps
from core.modules import module_active
from django.db.models import Case, When
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables


FIRST_ROUTE_DAY = date(2009, 1, 1)
NEARBY_DAYS = timedelta(days=2)
ROUTE_LIMIT = 24
ENCRYPTED_BYTES_LIMIT = 32 * 1024 * 1024
POINT_LIMIT = 5_000


@sensitive_variables()
def _route_source(owner):
    if not apps.is_installed("health") or not getattr(owner, "pk", None) or not module_active(owner, "health"):
        return None

    from health.google import HealthError, data_cipher, decrypt
    from health.models import ExerciseRoute, GoogleHealthConnection

    index = GoogleHealthConnection.objects.filter(owner=owner, archive_authorized=True).values_list(
        "pk", "encrypted_archive_key",
    ).first()
    if index is None or index[1] is None:
        return None

    connection_id, encrypted_key = index
    routes = ExerciseRoute.objects.filter(
        measurement__stream__connection_id=connection_id,
        measurement__stream__connection__owner=owner,
        measurement__stream__connection__archive_authorized=True,
        measurement__stream__kind="exercise",
        encrypted_tcx__isnull=False,
    )
    try:
        cipher = data_cipher()
        return routes, cipher, decrypt(cipher, encrypted_key)
    except HealthError:
        return None


@sensitive_variables()
def _keyed_days(first, last, key):
    from health.archive_api import archive_key

    for day_number in range(last.toordinal(), first.toordinal() - 1, -1):
        day = date.fromordinal(day_number)
        yield day, archive_key(key, "day", day.isoformat())


@sensitive_variables()
def _route_blobs(routes, days):
    for day, day_key in days:
        files = routes.filter(measurement__day_key=day_key).order_by("-pk").values_list(
            "encrypted_tcx", "measurement__encrypted_payload",
        )
        for ciphertext, summary in files.iterator(chunk_size=1):
            yield day, ciphertext, summary


def _local_route_day(timestamp):
    try:
        return timezone.localtime(timestamp).date()
    except OverflowError:
        return None


@sensitive_variables()
def _single_day_start(cipher, summary):
    from health.archive_api import physical_time
    from health.google import HealthError, decrypt

    try:
        interval = json.loads(decrypt(cipher, summary))["time"]
        start, end = physical_time(interval["startTime"]), physical_time(interval["endTime"])
    except (AttributeError, HealthError, KeyError, TypeError, ValueError, OverflowError):
        return None
    start_day = _local_route_day(start)
    if start_day and start <= end and start_day == _local_route_day(end):
        return start
    return None


@sensitive_variables()
def _day_route_blobs(routes, days, cipher, target):
    # Keep newest-day-first ordering and the scan cap even for skipped files.
    by_key = {key: day for day, key in days}
    priority = Case(*(When(measurement__day_key=key, then=i) for i, key in enumerate(by_key)))
    summaries = routes.filter(measurement__day_key__in=list(by_key)).order_by(priority, "-pk").values_list(
        "pk", "measurement__day_key", "measurement__encrypted_payload",
    )[:ROUTE_LIMIT + 1]
    selected = {}
    for index, (pk, key, summary) in enumerate(summaries):
        if index == ROUTE_LIMIT:
            break
        start = _single_day_start(cipher, summary)
        if start is None or _local_route_day(start) == target:
            selected[pk] = (by_key[key], summary)

    def files():
        rows = routes.filter(pk__in=list(selected)).order_by(priority, "-pk").values_list("pk", "encrypted_tcx")
        for pk, ciphertext in rows.iterator(chunk_size=1):
            day, summary = selected[pk]
            yield day, ciphertext, summary

    return files(), len(summaries) > ROUTE_LIMIT


@sensitive_variables()
def _timed_routes(routes, cipher):
    from health.google import HealthError
    from health.tcx import parse_tcx

    remaining = ENCRYPTED_BYTES_LIMIT
    for index, (day, ciphertext, summary) in enumerate(islice(routes, ROUTE_LIMIT + 1)):
        if index == ROUTE_LIMIT or len(ciphertext) > remaining:
            yield day, [], True
            return
        remaining -= len(ciphertext)
        try:
            content = cipher.decrypt(bytes(ciphertext))
            tracks = parse_tcx(content, include_times=True)
            if not tracks and (start := _single_day_start(cipher, summary)) is not None:
                # Older exports sometimes lack point times. Only use them
                # when the archived interval puts the whole workout on one day.
                tracks = [[(start, point) for point in track] for track in parse_tcx(content)]
            yield day, tracks, False
        except (InvalidToken, HealthError):
            yield day, [], True


@sensitive_variables()
def _points_on_day(timed_segments, day):
    for track in timed_segments:
        part = []
        for timestamp, coordinates in track:
            on_day = _local_route_day(timestamp) == day
            if part and (not on_day or not timedelta(0) <= timestamp - part[-1][0] <= timedelta(minutes=15)):
                yield part
                part = []
            if on_day:
                part.append((timestamp, list(coordinates)))
        if part:
            yield part


@sensitive_variables()
def _sample_segments(segments, count):
    selected = {index * (count - 1) // (POINT_LIMIT - 1) for index in range(POINT_LIMIT)}
    offset = 0
    for segment in segments:
        points = [point for index, point in enumerate(segment, offset) if index in selected]
        if points:
            yield points
        offset += len(segment)


@sensitive_variables()
def timed_health_segments(owner, day):
    """Return date-filtered geometry and whether an archive/map limit was hit."""
    first = max(FIRST_ROUTE_DAY, day - NEARBY_DAYS)
    last = min(timezone.localdate() + NEARBY_DAYS, day + NEARBY_DAYS)
    if first > last:
        return [], False
    source = _route_source(owner)
    if source is None:
        return [], False

    routes, cipher, key = source
    blobs, limited = _day_route_blobs(routes, _keyed_days(first, last, key), cipher, day)
    dated_segments = []
    for _, tracks, truncated in _timed_routes(blobs, cipher):
        dated_segments.extend(_points_on_day(tracks, day))
        limited |= truncated
    dated_segments.sort(key=lambda segment: segment[0][0])
    count = sum(map(len, dated_segments))
    if count > POINT_LIMIT:
        return list(_sample_segments(dated_segments, count)), True
    return dated_segments, limited


@sensitive_variables()
def health_segments(owner, day):
    segments, limited = timed_health_segments(owner, day)
    return [[coordinates for _, coordinates in segment] for segment in segments], limited


@sensitive_variables()
def latest_health_day(owner):
    """Find a recent local route point without decrypting an archive history."""
    source = _route_source(owner)
    if source is None:
        return None

    routes, cipher, key = source
    # Read only distinct, keyed workout dates. Neither file content nor the
    # original date needs to be stored in an additional unencrypted index.
    present_keys = set(routes.order_by().values_list("measurement__day_key", flat=True).distinct())
    if not present_keys:
        return None
    today = timezone.localdate()
    days = (
        (day, day_key)
        for day, day_key in _keyed_days(FIRST_ROUTE_DAY, today + NEARBY_DAYS, key)
        if day_key in present_keys
    )
    latest = None
    for archive_day, tracks, _ in _timed_routes(_route_blobs(routes, days), cipher):
        if latest and archive_day < latest - NEARBY_DAYS:
            break
        for track in tracks:
            for timestamp, _ in track:
                point_day = _local_route_day(timestamp)
                if point_day and FIRST_ROUTE_DAY <= point_day <= today and (latest is None or latest < point_day):
                    latest = point_day
    return latest
