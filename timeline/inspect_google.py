"""Read-only, offline inspection of an Android Google Maps Timeline export."""

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sys


MAX_SOURCE_BYTES = 128 * 1024 * 1024
SEGMENT_KINDS = ("visit", "activity", "timelinePath", "timelineMemory")
SIGNAL_KINDS = ("position", "wifiScan", "activityRecord")
ROOT_KEYS = {"semanticSegments", "rawSignals", "userLocationProfile"}
COORDINATE = r"[+-]?[0-9]+(?:\.[0-9]+)?"
DEGREES = re.compile(rf"\s*({COORDINATE})°\s*,\s*({COORDINATE})°\s*")
TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]+)?(?:Z|[+-][0-9]{2}:[0-9]{2})"
)


class TimelineInspectionError(ValueError):
    """An input or format error without source data in its message."""


def _unique_keys(items):
    result = {}
    for key, value in items:
        if key in result:
            raise TimelineInspectionError("JSON enthält einen mehrfach vergebenen Schlüssel.")
        result[key] = value
    return result


def _reject_constant(_value):
    raise TimelineInspectionError("JSON enthält eine Zahl außerhalb des JSON-Standards.")


def _load(source):
    raw = source.read(MAX_SOURCE_BYTES + 1)
    if len(raw) > MAX_SOURCE_BYTES:
        raise TimelineInspectionError("Export überschreitet die Vorschaugrenze von 128 MiB.")
    try:
        document = json.loads(
            raw.decode("utf-8-sig"), object_pairs_hook=_unique_keys, parse_constant=_reject_constant
        )
    except TimelineInspectionError:
        raise
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise TimelineInspectionError("Export enthält kein gültiges UTF-8-JSON.") from error
    return document, raw, hashlib.sha256(raw).hexdigest()


def _timestamp(value):
    if isinstance(value, str) and TIMESTAMP.fullmatch(value):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    return None


def _local_time(record, prefix, time):
    offset = record.get(f"{prefix}TimeTimezoneUtcOffsetMinutes")
    if time is not None and type(offset) is int and -1440 < offset < 1440:
        try:
            return time.astimezone(timezone(timedelta(minutes=offset)))
        except OverflowError:
            pass
    return time


def _field(parent, *keys):
    for key in keys:
        if not isinstance(parent, dict):
            return None
        parent = parent.get(key)
    return parent


def _coordinates(value):
    match = DEGREES.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        return None
    latitude, longitude = map(float, match.groups())
    if -90 <= latitude <= 90 and -180 <= longitude <= 180:
        return latitude, longitude
    return None


def _range_label(first, last):
    if first is None:
        return None
    return {"first_local_date": first.date().isoformat(), "last_local_date": last.date().isoformat()}


def _inspect_segments(segments, issues):
    kinds = Counter()
    path_points = 0
    first = last = None
    for segment in segments:
        fields = [key for key in SEGMENT_KINDS if isinstance(segment, dict) and key in segment]
        if len(fields) != 1:
            issues["missing_or_ambiguous_segment_kind"] += 1
            continue
        kind = fields[0]
        kinds[kind] += 1
        start = _timestamp(segment.get("startTime"))
        end = _timestamp(segment.get("endTime"))
        valid_interval = start is not None and end is not None and start <= end
        if valid_interval:
            local_start = _local_time(segment, "start", start)
            local_end = _local_time(segment, "end", end)
            first = local_start if first is None else min(first, local_start)
            last = local_end if last is None else max(last, local_end)
        else:
            issues["invalid_segment_interval"] += 1

        payload = segment[kind]
        if kind == "visit":
            coordinate = _field(payload, "topCandidate", "placeLocation", "latLng")
            if _coordinates(coordinate) is None:
                issues["missing_or_invalid_visit_coordinate"] += 1
        elif kind == "activity":
            if not (_coordinates(_field(payload, "start", "latLng"))
                    and _coordinates(_field(payload, "end", "latLng"))):
                issues["missing_or_invalid_activity_endpoints"] += 1
        elif kind == "timelinePath":
            if not isinstance(payload, list) or not payload:
                issues["missing_or_empty_path"] += 1
                continue
            path_points += len(payload)
            previous_time = None
            for point in payload:
                time = _timestamp(_field(point, "time"))
                if time is None or _coordinates(_field(point, "point")) is None:
                    issues["invalid_path_point"] += 1
                    continue
                if valid_interval and not start <= time <= end:
                    issues["path_point_outside_segment_interval"] += 1
                if previous_time is not None and time < previous_time:
                    issues["path_point_out_of_order"] += 1
                previous_time = time
    return {
        "entries": len(segments),
        "kinds": dict(sorted(kinds.items())),
        "path_points": path_points,
        "coverage": _range_label(first, last),
    }


def _inspect_signals(signals, issues):
    kinds = Counter()
    first = last = None
    for signal in signals:
        fields = [key for key in SIGNAL_KINDS if isinstance(signal, dict) and key in signal]
        if len(fields) != 1:
            issues["missing_or_ambiguous_raw_signal_kind"] += 1
            continue
        kind = fields[0]
        kinds[kind] += 1
        if kind == "position":
            position = signal[kind]
            time = _timestamp(_field(position, "timestamp"))
            if time is None or _coordinates(_field(position, "LatLng")) is None:
                issues["invalid_raw_position"] += 1
                continue
            first = time if first is None else min(first, time)
            last = time if last is None else max(last, time)
    return {"entries": len(signals), "kinds": dict(sorted(kinds.items())), "coverage": _range_label(first, last)}


def inspect_google_timeline(source):
    """Return aggregate diagnostics for a binary file, without saving its contents."""
    document, raw, digest = _load(source)
    return _inspection_report(document, len(raw), digest)


def _inspection_report(document, size, digest):
    if not isinstance(document, dict) or not isinstance(document.get("semanticSegments"), list):
        raise TimelineInspectionError("Unbekanntes Format. Erwartet wird ein Android-Export mit semanticSegments-Liste.")
    if not isinstance(document.get("rawSignals", []), list):
        raise TimelineInspectionError("rawSignals hat nicht das erwartete Listenformat.")
    issues = Counter()
    segments = _inspect_segments(document["semanticSegments"], issues)
    signals = _inspect_signals(document.get("rawSignals", []), issues)
    if "userLocationProfile" in document and not isinstance(document["userLocationProfile"], dict):
        issues["unexpected_location_profile_shape"] += 1
    return {
        "format": "google-maps-android-semantic-segments",
        "bytes": size,
        "sha256": digest,
        "semantic_segments": segments,
        "raw_signals": signals,
        "location_profile_present": "userLocationProfile" in document,
        "unknown_root_fields": len(document.keys() - ROOT_KEYS),
        "issues": dict(sorted(issues.items())),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Prüft einen Google-Maps-Zeitachsenexport lokal und lesend.")
    parser.add_argument("source", type=Path, help="Pfad zur unveränderten JSON-Datei")
    args = parser.parse_args(argv)
    try:
        with args.source.open("rb") as source:
            report = inspect_google_timeline(source)
    except OSError:
        print("Exportdatei konnte nicht gelesen werden.", file=sys.stderr)
        return 2
    except TimelineInspectionError as error:
        print(error, file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
