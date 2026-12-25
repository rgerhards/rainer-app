from base64 import urlsafe_b64encode
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from xml.etree.ElementTree import Element, SubElement, tostring

from django.views.decorators.debug import sensitive_variables

from .gpx import _instant, _read_gpx, analyze
from .models import Track
from .route_sample_v1 import route_geometry


GPX_NAMESPACE = "http://www.topografix.com/GPX/1/1"
RECORDING_NAMESPACE = "https://rainer-gerhards.de/ns/track-recording/1"
SOURCE_PREFIX = "android-"
END_REASONS = {
    "manual": "Manuell beendet",
    "timeout": "Zeitlimit erreicht",
    "suspected_car": "Vermutete Autofahrt ohne Bluetooth",
    "car": "Fahrt im eigenen Fahrzeug erkannt",
}
POINT_EXTENSIONS = ("accuracy_m", "altitude_wgs84_m", "vertical_accuracy_m", "battery_percent")
MAX_POINT_GAP = timedelta(minutes=15)


def _decimal(value):
    # GPX uses xsd:decimal, which has no exponent notation.
    return format(Decimal(str(value)), "f")


@sensitive_variables()
def build_gpx(client_id, started_at, ended_at, end_reason, points):
    root = Element("gpx", {
        "xmlns": GPX_NAMESPACE,
        "xmlns:rainer": RECORDING_NAMESPACE,
        "version": "1.1",
        "creator": "Rainer",
    })
    metadata = SubElement(root, "metadata")
    SubElement(metadata, "time").text = started_at.isoformat()
    recording = SubElement(SubElement(metadata, "extensions"), "rainer:recording")
    SubElement(recording, "rainer:client_id").text = str(client_id)
    SubElement(recording, "rainer:ended_at").text = ended_at.isoformat()
    SubElement(recording, "rainer:end_reason").text = end_reason
    track = SubElement(root, "trk")
    SubElement(track, "name").text = "Android-Aufzeichnung"
    segment = SubElement(track, "trkseg")
    previous_time = started_at
    for point in points:
        instant = point["recorded_at"]
        if len(segment) and instant - previous_time > MAX_POINT_GAP:
            segment = SubElement(track, "trkseg")
        previous_time = instant
        fix = SubElement(segment, "trkpt", {
            "lat": _decimal(point["latitude"]),
            "lon": _decimal(point["longitude"]),
        })
        if point["altitude_m"] is not None:
            SubElement(fix, "ele").text = _decimal(point["altitude_m"])
        SubElement(fix, "time").text = instant.isoformat()
        values = {key: point[key] for key in POINT_EXTENSIONS if point[key] is not None}
        if values:
            extensions = SubElement(fix, "extensions")
            for key, value in values.items():
                SubElement(extensions, f"rainer:{key}").text = _decimal(value)
    return tostring(root, encoding="utf-8", xml_declaration=True)


@sensitive_variables()
def recording_defaults(raw):
    derived = analyze(raw)
    return {
        **derived,
        "source_sha256": sha256(raw).hexdigest(),
        "original_gpx": raw,
        "route_sample": route_geometry(derived["segments"], derived["quality_issues"]),
    }


@sensitive_variables()
def store_recording(owner_id, client_id, defaults):
    # Outdooractive uses exclusively numeric IDs. A compact, reversible UUID fits the existing field.
    source_id = SOURCE_PREFIX + urlsafe_b64encode(client_id.bytes).decode("ascii").rstrip("=")
    return Track.objects.only("pk", "source_sha256").get_or_create(
        owner_id=owner_id, source_id=source_id, defaults=defaults,
    )


@sensitive_variables()
def recording_details(raw):
    root, qname = _read_gpx(raw)
    metadata = root.find(qname + "metadata")
    if metadata is None:
        return None
    recording = metadata.find(f"{qname}extensions/{{{RECORDING_NAMESPACE}}}recording")
    if recording is None:
        return None
    extension = f"{{{RECORDING_NAMESPACE}}}"
    return {
        "client_id": recording.findtext(extension + "client_id"),
        "started_at": _instant(metadata.findtext(qname + "time") or ""),
        "ended_at": _instant(recording.findtext(extension + "ended_at") or ""),
        "end_reason": END_REASONS.get(recording.findtext(extension + "end_reason")),
    }
