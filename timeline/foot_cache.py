"""Persist only derived Android diary paths. Never use comparison tracks as inputs."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path

from django.conf import settings
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from . import foot_display
from .location_diary import _diary_data
from .mode_models import MovementDay


WALK_VERSION = 1
SHAPES = ("footEdges", "footSegments")


@lru_cache(maxsize=1)
def _extract_hash(path, identity):
    # Stable across hosts, remounts and deployments with identical map content.
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def walk_version():
    if not settings.FOOT_OSM_FILE:
        return ""
    path = Path(settings.FOOT_OSM_FILE)
    try:
        stat = path.stat()
        if stat.st_size > foot_display.MAX_EXTRACT_BYTES:
            return ""
        digest = _extract_hash(path, (stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size))
    except OSError:
        return ""
    return hashlib.sha256(f"{WALK_VERSION}:{digest}".encode()).hexdigest()


def _has_walk(summary):
    return summary and any(s["mode"] == "foot" for s in summary["movement"])


@sensitive_variables()
def _fingerprint(summary, segments):
    # Index-based shapes require the same segment layout, including raw positions
    # outside a walk. Only movement attributes consumed by add_diary_paths matter.
    fields = ("mode", "segment", "from_index", "to_index", "map_kind", "parking_return", "doze_bridge")
    digest = hashlib.sha256()
    for segment in segments:
        digest.update(b"|")
        for p in segment:
            digest.update(json.dumps([str(p.point_id), p.recorded_at.isoformat(),
                                      p.latitude, p.longitude, p.accuracy]).encode())
    digest.update(json.dumps([[s.get(k) for k in fields] for s in summary["movement"]]).encode())
    digest.update(json.dumps(summary["segmentWaypoints"], sort_keys=True).encode())
    return digest.hexdigest()


@sensitive_variables()
def apply_walks(owner, day, summary, segments):
    if not _has_walk(summary) or not (version := walk_version()):
        return
    geometry = MovementDay.objects.filter(
        owner=owner, day=day, walk_version=version, walk_pending=False,
        walk_fingerprint=_fingerprint(summary, segments),
    ).values_list("walk_geometry", flat=True).first()
    if geometry:
        summary.update({key: geometry[key] for key in SHAPES if key in geometry})


@sensitive_variables()
def analyze_walks(owner, day):
    version = walk_version()
    if not version:
        return "cached"
    row = MovementDay.objects.filter(owner=owner, day=day).only(
        "walk_version", "walk_pending", "walk_fingerprint", "walk_analyzed_at", "analyzed_at", "segments",
    ).first()
    if not row:
        return "cached"
    summary = None
    fingerprint = ""
    if any(s["mode"] == "foot" for s in row.segments):
        segments, _, summary = _diary_data(owner, day, walks_only=True)
        if _has_walk(summary):
            fingerprint = _fingerprint(summary, segments)
    if row.walk_version == version and not row.walk_pending and row.walk_fingerprint == fingerprint:
        return "cached"

    pending = False
    geometry = {}
    if fingerprint:
        if foot_display._index() is None:
            pending = True
        else:
            foot_display.add_diary_paths(summary, segments)
            geometry = {key: summary[key] for key in SHAPES if key in summary}
    # A concurrent edit, movement analysis or map replacement wins over this run.
    if version != walk_version():
        return "pending"
    saved = MovementDay.objects.filter(
        pk=row.pk, analyzed_at=row.analyzed_at, walk_analyzed_at=row.walk_analyzed_at,
    ).update(walk_geometry=geometry, walk_version=version, walk_fingerprint=fingerprint,
             walk_pending=pending, walk_analyzed_at=timezone.now())
    return "pending" if pending or not saved else "updated"
