"""Day-map geometry from timestamped points in the owner's imported GPX tracks."""

from datetime import datetime, time, timedelta
from xml.etree.ElementTree import ParseError

from defusedxml.ElementTree import fromstring
from defusedxml.common import DefusedXmlException
from django.apps import apps
from core.modules import module_active
from django.db.models import Q
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from tracks.gpx import GPX_PREFIXES, MAX_GPX_BYTES, MAX_POINTS, _instant, _number


TRACK_LIMIT = 12
POINT_LIMIT = 4000


def _owned_tracks(owner):
    if not apps.is_installed("tracks") or not module_active(owner, "tracks"):
        return None
    return apps.get_model("tracks", "Track").objects.filter(
        owner=owner, started_at__isnull=False, valid_point_count__gt=0,
    ).alias(last_at=Coalesce("ended_at", "started_at"))


@sensitive_variables()
def _timed_points(original, point_limit):
    if not 0 < len(original) <= MAX_GPX_BYTES:
        return
    try:
        root = fromstring(bytes(original), forbid_dtd=True)
    except (DefusedXmlException, ParseError, LookupError, ValueError):
        return
    namespace = GPX_PREFIXES.get(root.tag)
    if namespace is None:
        return
    point_count = 0
    for source in root.iterfind(f"{namespace}trk/{namespace}trkseg"):
        for point in source.iterfind(f"{namespace}trkpt"):
            point_count += 1
            if point_count > MAX_POINTS or point_count > point_limit:
                return
            instant = _instant(point.findtext(f"{namespace}time") or "")
            lat = _number(point.get("lat"), -90, 90)
            lon = _number(point.get("lon"), -180, 180)
            if instant and lat is not None and lon is not None:
                yield instant, [round(lat, 6), round(lon, 6)]
            else:
                yield None
        yield None


@sensitive_variables()
def _clipped_segments(original, start, end, point_limit):
    segments, segment = [], []
    for point in _timed_points(original, point_limit):
        on_day = point is not None and start <= point[0] < end
        if segment and (not on_day or not timedelta(0) <= point[0] - segment[-1][0] <= timedelta(minutes=15)):
            segments.append(segment)
            segment = []
        if on_day:
            segment.append(point)
    if segment:
        segments.append(segment)
    return segments


def _sample(segments, limit):
    total = sum(map(len, segments))
    if total <= limit:
        return segments, False
    indices = {index * (total - 1) // (limit - 1) for index in range(limit)}
    result = []
    offset = 0
    for segment in segments:
        kept = [point for index, point in enumerate(segment, offset) if index in indices]
        if kept:
            result.append(kept)
        offset += len(segment)
    return result, True


@sensitive_variables()
def timed_track_segments(owner, day, *, events=None):
    owned = _owned_tracks(owner)
    if owned is None:
        return [], False
    zone = timezone.get_current_timezone()
    start = datetime.combine(day, time.min, tzinfo=zone)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
    candidates = list(owned.filter(started_at__lt=end).filter(
        Q(ended_at__gte=start) | Q(started_at__gte=start),
    ).values_list("pk", flat=True).order_by("started_at", "pk")[:TRACK_LIMIT + 1])
    limited = len(candidates) > TRACK_LIMIT
    result = []
    limit = POINT_LIMIT // max(1, min(len(candidates), TRACK_LIMIT))
    for pk in candidates[:TRACK_LIMIT]:
        # The effective point count excludes any points after a corrected endpoint.
        raw = owned.filter(pk=pk).values_list("original_gpx", "point_count", "title").first()
        segments = _clipped_segments(raw[0], start, end, raw[1]) if raw else []
        sampled, truncated = _sample(segments, limit)
        result.extend(sampled)
        if sampled and events is not None:
            instant, point = sampled[0][0]
            events.append({"at": instant.isoformat(), "point": point, "title": raw[2] or "Tour",
                           "url": reverse("tracks:detail", args=[pk])})
        limited |= truncated
    return result, limited


@sensitive_variables()
def track_segments(owner, day):
    segments, limited = timed_track_segments(owner, day)
    return [[coordinates for _, coordinates in segment] for segment in segments], limited


@sensitive_variables()
def latest_track_day(owner):
    owned = _owned_tracks(owner)
    if owned is None:
        return None
    latest = None
    candidates = owned.only("started_at", "ended_at", "quality_issues").order_by("-last_at", "-pk")
    for track in candidates.iterator(chunk_size=30):
        candidate = track.ended_at or track.started_at
        if latest and timezone.localdate(candidate) <= latest:
            break
        if "invalid_position" in track.quality_issues:
            raw = owned.filter(pk=track.pk).values_list("original_gpx", "point_count").first()
            candidate = max((point[0] for point in _timed_points(*raw) if point), default=None) if raw else None
        if candidate:
            day = timezone.localdate(candidate)
            latest = max(latest, day) if latest else day
    return latest
