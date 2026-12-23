from datetime import datetime, timezone
from hashlib import sha256
import json
from math import asin, cos, isfinite, radians, sin, sqrt
from xml.etree.ElementTree import ParseError

from defusedxml.ElementTree import fromstring
from defusedxml.common import DefusedXmlException


ANALYSIS_VERSION = 2
MAX_GPX_BYTES = 8 * 1024 * 1024
MAX_POINTS = 100_000
EARTH_RADIUS_M = 6_371_008.8
PAUSE_RADIUS_M = 25
GPX_NAMESPACES = ("http://www.topografix.com/GPX/1/0", "http://www.topografix.com/GPX/1/1", "")
GPX_PREFIXES = {f"{{{ns}}}gpx": f"{{{ns}}}" for ns in GPX_NAMESPACES if ns} | {"gpx": ""}
ISSUE_LABELS = {
    "few_points": "Weniger als zwei gültige GPS-Punkte",
    "invalid_position": "GPS-Koordinate fehlt oder liegt außerhalb des gültigen Bereichs",
    "missing_time": "Zeitangabe fehlt",
    "invalid_time": "Zeitangabe ist ungültig oder ohne Zeitzone",
    "time_reversal": "Zeit läuft rückwärts",
    "same_time_move": "Verschiedene Positionen zum selben Zeitpunkt",
    "time_gap": "Mehr als 15 Minuten zwischen zwei aufeinanderfolgenden Punkten",
    "position_jump": "Mehr als 2 km zwischen zwei aufeinanderfolgenden Punkten",
    "high_speed": "Aufeinanderfolgende Punkte ergeben mehr als 55 km/h",
    "missing_elevation": "Höhenangabe fehlt",
    "invalid_elevation": "Höhenangabe ist ungültig oder liegt außerhalb von −500 bis 9.000 m",
    "elevation_jump": "Mehr als 250 m Höhenunterschied zwischen zwei aufeinanderfolgenden Punkten",
    "segment_break": "Mehrere GPX-Segmente in der Quelldatei",
}


def _number(text, lower, upper):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if isfinite(value) and lower <= value <= upper else None


def _instant(text):
    try:
        value = datetime.fromisoformat(text.strip())
        return value.astimezone(timezone.utc) if value.tzinfo else None
    except (OverflowError, ValueError):
        return None


def distance_between(previous, current):
    lat1, lon1 = map(radians, previous)
    lat2, lon2 = map(radians, current)
    a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(sqrt(min(1, a)))


def _read_gpx(raw):
    if not raw or len(raw) > MAX_GPX_BYTES:
        raise ValueError("GPX-Dateigröße außerhalb des unterstützten Bereichs.")
    try:
        root = fromstring(raw, forbid_dtd=True)
    except (DefusedXmlException, ParseError, LookupError, ValueError) as error:
        raise ValueError("Datei ist kein unterstütztes GPX-XML.") from error
    qname = GPX_PREFIXES.get(root.tag)
    if qname is None:
        raise ValueError("GPX-Wurzelelement fehlt.")
    return root, qname


def _position(point):
    lat = _number(point.get("lat"), -90, 90)
    lon = _number(point.get("lon"), -180, 180)
    return (lat, lon) if lat is not None and lon is not None else None


def editable_segments(raw):
    """Return positioned points with their original XML indices and timestamps."""
    root, qname = _read_gpx(raw)
    segments = []
    point_index = 0
    for source_segment in root.iterfind(f"{qname}trk/{qname}trkseg"):
        segment = []
        for point in source_segment.iterfind(qname + "trkpt"):
            point_index += 1
            if point_index > MAX_POINTS:
                raise ValueError("GPX-Datei enthält zu viele GPS-Punkte.")
            position = _position(point)
            if position is None:
                if segment:
                    segments.append(segment)
                    segment = []
                continue
            lat, lon = position
            segment.append({
                "index": point_index, "lat": lat, "lon": lon,
                "time": _instant(point.findtext(qname + "time") or ""),
            })
        if segment:
            segments.append(segment)
    return segments


def analyze(raw, *, end_index=None):
    """Derive a view of the GPX, optionally ending at an inclusive original point index."""
    if end_index is not None and (type(end_index) is not int or not 1 <= end_index <= MAX_POINTS):
        raise ValueError("Ungültiger GPS-Endpunkt.")
    root, qname = _read_gpx(raw)

    def child_text(element, name):
        return (element.findtext(qname + name) or "").strip()

    issues = {}

    def flag(code, point=None):
        issue = issues.setdefault(code, {"count": 0, "points": []})
        issue["count"] += 1
        if point is not None and len(issue["points"]) < 8:
            issue["points"].append(point)

    tracks = root.findall(qname + "trk")
    title = next((name for trk in tracks if (name := child_text(trk, "name"))), "")
    metadata = root.find(qname + "metadata")
    if not title:
        title = child_text(metadata if metadata is not None else root, "name")
    source_segments = [segment for trk in tracks for segment in trk.findall(qname + "trkseg")]
    segments = []
    point_count = valid_point_count = 0
    distance = ascent = descent = 0.0
    elevation_pairs = 0
    started_at = ended_at = max_speed = None

    for segment_index, source_segment in enumerate(source_segments):
        if segment_index == 1:
            flag("segment_break")
        segment = []
        previous_position = previous_time = previous_elevation = None
        for point in source_segment.iterfind(qname + "trkpt"):
            point_count += 1
            if point_count > MAX_POINTS:
                raise ValueError("GPX-Datei enthält zu viele GPS-Punkte.")
            position = _position(point)
            time_text = child_text(point, "time")
            instant = _instant(time_text)
            elevation_text = child_text(point, "ele")
            elevation = _number(elevation_text, -500, 9_000)

            if position is None:
                flag("invalid_position", point_count)
                if segment:
                    segments.append(segment)
                    segment = []
            else:
                valid_point_count += 1
                segment.append([round(coordinate, 6) for coordinate in position])

            if instant is None:
                flag("invalid_time" if time_text else "missing_time", point_count)
            else:
                started_at = instant if started_at is None else min(instant, started_at)
                ended_at = instant if ended_at is None else max(instant, ended_at)

            if elevation is None:
                flag("invalid_elevation" if elevation_text else "missing_elevation", point_count)

            step = 0.0
            has_position_pair = previous_position is not None and position is not None
            if has_position_pair:
                step = distance_between(previous_position, position)
                distance += step
                if step > 2_000:
                    flag("position_jump", point_count)
                if previous_elevation is not None and elevation is not None:
                    elevation_pairs += 1
                    difference = elevation - previous_elevation
                    if abs(difference) > 250:
                        flag("elevation_jump", point_count)
                    ascent += max(difference, 0)
                    descent += max(-difference, 0)

            if previous_time is not None and instant is not None:
                elapsed = (instant - previous_time).total_seconds()
                if elapsed < 0:
                    flag("time_reversal", point_count)
                elif elapsed == 0 and step > 0:
                    flag("same_time_move", point_count)
                elif elapsed > 0:
                    if elapsed > 900 and (not has_position_pair or step > PAUSE_RADIUS_M):
                        flag("time_gap", point_count)
                    if has_position_pair:
                        speed = step / elapsed * 3.6
                        max_speed = speed if max_speed is None else max(speed, max_speed)
                        if speed > 55:
                            flag("high_speed", point_count)

            previous_position, previous_time, previous_elevation = position, instant, elevation
            if point_count == end_index:
                if position is None:
                    raise ValueError("Am GPS-Endpunkt fehlt eine gültige Position.")
                break
        if segment:
            segments.append(segment)
        if point_count == end_index:
            break

    if end_index is not None and point_count != end_index:
        raise ValueError("Der GPS-Endpunkt liegt außerhalb der Originalaufzeichnung.")
    if valid_point_count < 2:
        flag("few_points")
    geometry = json.dumps(segments, separators=(",", ":")).encode("ascii")
    return {
        "title": title[:250],
        "started_at": started_at,
        "ended_at": ended_at,
        "point_count": point_count,
        "valid_point_count": valid_point_count,
        "segments": segments,
        "geometry_sha256": sha256(geometry).hexdigest() if segments else "",
        "distance_m": round(distance),
        "duration_s": round((ended_at - started_at).total_seconds()) if started_at != ended_at else None,
        "ascent_m": round(ascent) if elevation_pairs else None,
        "descent_m": round(descent) if elevation_pairs else None,
        "max_speed_kmh": round(max_speed, 1) if max_speed is not None else None,
        "quality_issues": issues,
        "analysis_version": ANALYSIS_VERSION,
    }
