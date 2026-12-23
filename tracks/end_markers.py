from hashlib import sha256

from django.db import router, transaction

from .gpx import analyze
from .models import Track, TrackEndMarker
from .route_sample_v1 import route_geometry


def _original_bytes(track):
    raw = bytes(track.original_gpx)
    if sha256(raw).hexdigest() != track.source_sha256:
        raise ValueError("Die Originalaufzeichnung stimmt nicht mit ihrer Prüfsumme überein.")
    return raw


def apply_end_marker(track):
    """Attach original end and distance to a track with a current correction."""
    marker = getattr(track, "end_marker", None)
    if marker is None or marker.end_index is None or marker.source_sha256 != track.source_sha256:
        return False
    original = analyze(_original_bytes(track))
    track.original_distance_m = original["distance_m"]
    track.original_ended_at = original["ended_at"]
    track.original_point_count = original["point_count"]
    return True


def set_end_marker(track, index, reason, automatic=False):
    """Save a source-bound decision and its derived track fields in one transaction."""
    if track.pk is None:
        raise ValueError("Die Aufzeichnung wurde noch nicht gespeichert.")
    if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 250:
        raise ValueError("Die Begründung muss zwischen 1 und 250 Zeichen enthalten.")
    if automatic and index is None:
        raise ValueError("Nur eine manuelle Entscheidung kann das Originalende wiederherstellen.")

    database = router.db_for_write(Track, instance=track)
    with transaction.atomic(using=database):
        current = Track.objects.using(database).select_for_update().get(pk=track.pk)
        if current.source_sha256 != track.source_sha256:
            raise ValueError("Die Originalaufzeichnung wurde zwischenzeitlich geändert.")
        marker = getattr(current, "end_marker", None)
        if automatic and marker is not None and not marker.automatic:
            return None

        raw = _original_bytes(current)
        original = analyze(raw)
        if index is None:
            derived = original
        else:
            if type(index) is not int or not 2 <= index < original["point_count"]:
                raise ValueError("Wähle einen GPS-Endpunkt vor dem Ende der Originalaufzeichnung.")
            derived = analyze(raw, end_index=index)
            if derived["valid_point_count"] < 2:
                raise ValueError("Bis zum gewählten Ende müssen zwei gültige GPS-Punkte vorliegen.")
        derived.pop("title")
        derived["route_sample"] = route_geometry(derived["segments"], derived["quality_issues"])

        marker, _ = TrackEndMarker.objects.using(database).update_or_create(
            track=current,
            defaults={
                "end_index": index, "reason": reason.strip(), "automatic": automatic,
                "source_sha256": current.source_sha256,
            },
        )
        for field, value in derived.items():
            setattr(current, field, value)
        current.save(using=database, update_fields=derived.keys())

    for field, value in derived.items():
        setattr(track, field, value)
    track.end_marker = marker
    return marker
