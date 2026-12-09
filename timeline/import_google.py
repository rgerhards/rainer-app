"""Import immutable Google Timeline records and retain every source occurrence."""

from collections import Counter
from hashlib import sha256
from itertools import islice
import json

from django.contrib.auth import get_user_model
from django.db import transaction

from .inspect_google import (
    SEGMENT_KINDS, SIGNAL_KINDS, _coordinates, _field, _inspection_report, _load, _local_time, _timestamp,
)
from .models import TimelineOccurrence, TimelinePoint, TimelineRecord, TimelineSource


def _records(document):
    for section, kinds in (("semanticSegments", SEGMENT_KINDS), ("rawSignals", SIGNAL_KINDS)):
        for ordinal, payload in enumerate(document.get(section, [])):
            matched = [kind for kind in kinds if isinstance(payload, dict) and kind in payload]
            kind = matched[0] if len(matched) == 1 else "unknown"
            yield section, ordinal, kind, payload
    if "userLocationProfile" in document:
        yield "userLocationProfile", 0, "profile", document["userLocationProfile"]


def _fingerprint(section, payload):
    value = json.dumps([section, payload], sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256(value.encode("ascii")).hexdigest()


def _record_dates(kind, payload):
    if kind in SEGMENT_KINDS:
        return _timestamp(payload.get("startTime")), _timestamp(payload.get("endTime"))
    if kind in SIGNAL_KINDS and isinstance(payload[kind], dict):
        time = _timestamp(payload[kind].get("deliveryTime" if kind == "wifiScan" else "timestamp"))
        return time, time
    return None, None


def _point_data(record):
    kind = record.kind
    if kind == "visit":
        yield _field(record.payload, kind, "topCandidate", "placeLocation", "latLng"), record.started_at
    elif kind == "activity":
        yield _field(record.payload, kind, "start", "latLng"), record.started_at
        yield _field(record.payload, kind, "end", "latLng"), record.ended_at
        yield (_field(record.payload, kind, "parking", "location", "latLng"),
               _timestamp(_field(record.payload, kind, "parking", "startTime")))
    elif kind == "timelinePath" and isinstance(record.payload[kind], list):
        for point in record.payload[kind]:
            yield _field(point, "point"), _timestamp(_field(point, "time"))
    elif kind == "position":
        yield _field(record.payload, kind, "LatLng"), record.started_at


def _create_points(records):
    points = []
    for record in records:
        for ordinal, (value, observed_at) in enumerate(_point_data(record)):
            coordinate = _coordinates(value)
            if coordinate is not None:
                points.append(TimelinePoint(
                    record=record, ordinal=ordinal, latitude=coordinate[0], longitude=coordinate[1],
                    observed_at=observed_at,
                ))
            if len(points) == 1000:
                TimelinePoint.objects.bulk_create(points)
                points.clear()
    TimelinePoint.objects.bulk_create(points)


def _process(owner, document, archive=None, progress=None):
    counts = Counter(new=0, already_present=0, repeated_in_source=0)
    fingerprints = set()
    records = iter(_records(document))
    processed = 0
    while batch := list(islice(records, 500)):
        entries = [
            (section, ordinal, kind, payload, _fingerprint(section, payload))
            for section, ordinal, kind, payload in batch
        ]
        new_records = {}
        existing = dict(TimelineRecord.objects.filter(
            owner=owner, sha256__in={entry[4] for entry in entries},
        ).values_list("sha256", "pk"))
        for section, ordinal, kind, payload, digest in entries:
            if digest in fingerprints:
                counts["repeated_in_source"] += 1
                continue
            fingerprints.add(digest)
            if digest in existing:
                counts["already_present"] += 1
                continue
            counts["new"] += 1
            if archive is not None:
                start, end = _record_dates(kind, payload)
                local_start = _local_time(payload, "start", start) if kind in SEGMENT_KINDS else start
                local_end = _local_time(payload, "end", end) if kind in SEGMENT_KINDS else end
                new_records[digest] = TimelineRecord(
                    owner=owner, sha256=digest, kind=kind, payload=payload,
                    local_start=local_start.date() if local_start else None,
                    local_end=local_end.date() if local_end else None,
                    started_at=start, ended_at=end,
                )
        if archive is not None:
            TimelineRecord.objects.bulk_create(new_records.values())
            _create_points(new_records.values())
            existing.update((digest, record.pk) for digest, record in new_records.items())
            TimelineOccurrence.objects.bulk_create([
                TimelineOccurrence(source=archive, record_id=existing[digest], section=section, ordinal=ordinal)
                for section, ordinal, kind, payload, digest in entries
            ])
        processed += len(entries)
        if progress is not None and processed % 10000 == 0:
            progress(processed)
    return dict(counts)


def import_google_timeline(owner, source, *, expected_sha256=None, progress=None):
    document, raw, digest = _load(source)
    report = _inspection_report(document, len(raw), digest)
    if expected_sha256 is None:
        return report | {
            "source_already_imported": TimelineSource.objects.filter(owner=owner, sha256=digest).exists(),
            "records": _process(owner, document, progress=progress),
        }
    if digest != expected_sha256:
        raise ValueError("Die SHA-256-Prüfsumme stimmt nicht mit der geprüften Vorschau überein.")
    if report["unknown_root_fields"]:
        raise ValueError("Unbekannte Hauptfelder müssen vor dem Import geprüft werden.")
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(
            pk=owner.pk, is_active=True, account__emergency=False,
        )
        if TimelineSource.objects.filter(owner=owner, sha256=digest).exists():
            return report | {"source_already_imported": True, "records": _process(owner, document, progress=progress)}
        archive = TimelineSource.objects.create(owner=owner, sha256=digest, original=raw, inspection=report)
        return report | {"source_already_imported": False, "records": _process(owner, document, archive, progress)}
