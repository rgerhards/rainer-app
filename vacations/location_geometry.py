"""Use only recorded fixes selected in a confirmed travel scope."""

from collections import defaultdict
from hashlib import sha256
from itertools import groupby
import json
from zoneinfo import ZoneInfo

from django.apps import apps
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from .location_access import trip_window
from .location_models import VacationLocationShare


FIX_LIMIT = 25_000
SECTION_LIMIT = 1_000


class LocationScopeTooLarge(ValueError):
    pass


def _batches(rows):
    batch = list(rows[:FIX_LIMIT + 1])
    if len(batch) > FIX_LIMIT:
        raise LocationScopeTooLarge
    return batch


def _timeline(owner):
    return apps.get_model("timeline", "TimelinePoint").objects.filter(
        record__owner=owner, record__kind__in=["timelinePath", "activity", "visit"],
    )


def _diary(owner):
    return apps.get_model("lunch", "LocationDiaryPoint").objects.filter(account__user=owner)


def _timeline_sections(owner, starts_at, ends_at, zone):
    from timeline.maps import _point_segments

    points = _batches(_timeline(owner).filter(observed_at__gte=starts_at, observed_at__lt=ends_at).only(
        "pk", "record_id", "ordinal", "latitude", "longitude", "observed_at",
    ).order_by("record_id", "ordinal"))
    kinds = dict(apps.get_model("timeline", "TimelineRecord").objects.filter(
        pk__in={point.record_id for point in points},
    ).values_list("pk", "kind"))
    for (record_id, _), group in groupby(points, key=lambda point: (
        point.record_id, point.observed_at.astimezone(zone).date(),
    )):
        for section in _point_segments(kinds[record_id], group):
            yield "timeline", [(point.pk, point.observed_at, point.latitude, point.longitude) for point in section]


def _diary_sections(owner, starts_at, ends_at, zone):
    from timeline.location_diary import _segments
    from timeline.location_rests import rest_intersections

    points = _batches(_diary(owner).filter(recorded_at__gte=starts_at, recorded_at__lt=ends_at).only(
        "pk", "point_id", "account_id", "session_id", "recorded_at", "latitude", "longitude", "accuracy", "missed",
    ).order_by("account_id", "recorded_at", "pk"))
    with timezone.override(zone):
        for (_, day), group in groupby(points, key=lambda point: (
            point.account_id, point.recorded_at.astimezone(zone).date(),
        )):
            samples = list(group)
            intersects_rest, _ = rest_intersections(owner, day, samples)
            sections, _ = _segments(samples, intersects_rest)
            for section in sections:
                yield "diary", [(point.pk, point.recorded_at, point.latitude, point.longitude) for point in section]


def _fingerprint(value):
    return sha256(json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode("ascii")).hexdigest()


def _reference(fix):
    pk, at, latitude, longitude = fix
    return [pk, _fingerprint([at.timestamp(), latitude, longitude])]


def _usable(fix):
    return -90 <= fix[2] <= 90 and -180 <= fix[3] <= 180


def _already_assigned(owner, vacation):
    """Prevent reusing fixes already confirmed for a different trip."""
    assigned = set()
    for segments in VacationLocationShare.objects.filter(owner=owner).exclude(vacation=vacation).values_list(
        "segments", flat=True,
    ).iterator():
        assigned.update((kind, pk) for kind, refs in segments for pk, _ in refs)
    return assigned


@sensitive_variables()
def preview_sections(vacation, owner, starts_at, ends_at, zone):
    if not apps.is_installed("timeline"):
        return []
    start, end = trip_window(vacation, zone, starts_at, ends_at)
    assigned = _already_assigned(owner, vacation)
    candidates = list(_timeline_sections(owner, start, end, zone))
    if apps.is_installed("lunch"):
        candidates.extend(_diary_sections(owner, start, end, zone))
    sections = []
    for kind, section in candidates:
        for usable, group in groupby(section, key=lambda fix: _usable(fix) and (kind, fix[0]) not in assigned):
            if not usable:
                continue
            fixes = list(group)
            references = [kind, [_reference(fix) for fix in fixes]]
            first = fixes[0][1].astimezone(zone)
            sections.append({
                "key": _fingerprint(references),
                "references": references,
                "kind": kind,
                "day": first.date(),
                "first": first,
                "last": fixes[-1][1].astimezone(zone),
                "is_span": fixes[0][1] != fixes[-1][1],
                "coordinates": [[latitude, longitude] for _, _, latitude, longitude in fixes],
            })
    if len(sections) > SECTION_LIMIT:
        raise LocationScopeTooLarge
    return sorted(sections, key=lambda section: (section["first"].timestamp(), section["key"]))


def preview_revision(sections):
    return _fingerprint([section["key"] for section in sections])


@sensitive_variables()
def received_geometry(share):
    """Read live source fixes to respect deletion and omit changed observations."""
    zone = ZoneInfo(share.time_zone)
    start, end = trip_window(share.vacation, zone, share.starts_at, share.ends_at)
    ids = defaultdict(set)
    for kind, refs in share.segments:
        ids[kind].update(pk for pk, _ in refs)
    points = defaultdict(dict)
    for kind, model, source, timestamp in [
        ("timeline", "timeline", _timeline, "observed_at"),
        ("diary", "lunch", _diary, "recorded_at"),
    ]:
        if ids[kind] and apps.is_installed(model):
            fixes = source(share.owner).filter(
                pk__in=ids[kind], **{f"{timestamp}__gte": start, f"{timestamp}__lt": end},
            ).values_list("pk", timestamp, "latitude", "longitude")
            points[kind] = {fix[0]: fix for fix in fixes.iterator()}
    days = {row.day for row in share.days.all()}
    geometry = []
    for kind, refs in share.segments:
        current = None
        for pk, fingerprint in refs:
            fix = points[kind].get(pk)
            if fix is None or fix[1].astimezone(zone).date() not in days or _reference(fix)[1] != fingerprint:
                current = None
                continue
            if current is None:
                current = []
                geometry.append(current)
            current.append([fix[2], fix[3]])
    return geometry
