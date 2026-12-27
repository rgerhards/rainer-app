from io import BytesIO
from math import cos, radians

from core.modules import module_active
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from .android_recordings import SOURCE_PREFIX, recording_details
from .end_marker_forms import EndTimeForm, point_at_or_before
from .end_markers import apply_end_marker, set_end_marker
from .gpx import ISSUE_LABELS, editable_segments
from .groups import route_groups
from .models import Hike, Track, TrackVacationAssignment


def _route_preview(points):
    """Fit the existing route sample into a 72 x 48 thumbnail."""
    if len(points) < 2:
        return ""
    lat, lon = points[0]
    scale = cos(radians(lat))
    coords = [(((x - lon + 180) % 360 - 180) * scale, lat - y) for y, x in points]
    xs, ys = zip(*coords)
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    ratio = max((max(xs) - min(xs)) / 64, (max(ys) - min(ys)) / 40)
    if not ratio:
        return ""
    return " ".join(f"{36 + (x - cx) / ratio:.1f},{24 + (y - cy) / ratio:.1f}" for x, y in coords)


@login_required
@require_safe
@never_cache
def overview(request):
    tracks = list(Track.objects.filter(owner=request.user).select_related("end_marker").only(
        "end_marker__end_index",
        "title", "source_id", "started_at", "point_count", "quality_issues",
        "valid_point_count", "geometry_sha256", "route_sample", "distance_m",
    ))
    page = Paginator(route_groups(tracks), 30).get_page(request.GET.get("seite"))
    visible = {track.pk: track for group in page for track in group}
    for track in visible.values():
        track.distance_km = track.distance_m / 1000
        track.preview = _route_preview(track.route_sample)
    if module_active(request.user, "vacations"):
        assignments = TrackVacationAssignment.objects.filter(
            track_id__in=visible.keys(), vacation__source__owner=request.user,
        ).select_related("vacation").only("track_id", "vacation__destination")
        for assignment in assignments:
            visible[assignment.track_id].trip = assignment.vacation
    return render(request, "tracks/overview.html", {"page": page, "track_count": len(tracks)})


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def detail(request, pk):
    owned = Track.objects.filter(owner=request.user)
    track = get_object_or_404(owned.select_related("end_marker").defer("original_gpx"), pk=pk)
    marker = getattr(track, "end_marker", None)
    corrected = apply_end_marker(track)
    time_form = EndTimeForm()
    editor_error = ""
    original_segments = ()
    original_point_count = track.original_point_count if corrected else track.point_count
    if original_point_count > 2 and track.valid_point_count >= 2:
        try:
            original_segments = editable_segments(track.original_gpx)
        except ValueError:
            # Keep the existing map and metrics available if parsing fails.
            pass
    valid_indices = [point["index"] for segment in original_segments for point in segment]
    can_edit = len(valid_indices) >= 2 and valid_indices[1] < original_point_count
    if request.method == "POST":
        decision = request.POST.get("decision")
        if decision == "time":
            time_form = EndTimeForm(request.POST)
        if not time_form.is_bound or time_form.is_valid():
            try:
                reason = "Originalstrecke manuell wiederhergestellt."
                index = None
                if decision != "reset":
                    if not can_edit:
                        raise ValueError("Für diesen Track lässt sich kein früheres Ende auswählen.")
                    if decision == "time":
                        index = point_at_or_before(original_segments, time_form.cleaned_data["end_time"])
                        reason = "Ende nach Uhrzeit gesetzt."
                    elif decision == "map":
                        try:
                            index = int(request.POST.get("end_index", ""))
                        except ValueError:
                            raise ValueError("Wähle zuerst einen Punkt auf der Karte.") from None
                        reason = "Ende auf der Karte gesetzt."
                    else:
                        raise ValueError("Unbekannte Aktion.")
                    if index not in valid_indices or not valid_indices[1] <= index < original_point_count:
                        raise ValueError("Wähle einen früheren Endpunkt, der mindestens zwei GPS-Punkte erhält.")
                set_end_marker(track, index, reason)
                messages.success(request, (
                    "Die Originalstrecke wird wieder verwendet." if index is None else "Das Track-Ende wurde gespeichert."
                ))
                return redirect("tracks:detail", pk=pk)
            except ValueError as exc:
                editor_error = str(exc)
    editor_data = None
    if can_edit:
        editor_data = {
            "segments": [
                [[point["lat"], point["lon"], point["index"], point["time"]] for point in segment]
                for segment in original_segments
            ],
            "endIndex": marker.end_index if corrected else None,
            "firstSelectable": valid_indices[1],
            "lastSelectable": original_point_count - 1,
            "timezone": timezone.get_current_timezone_name(),
        }
    duplicates = Q(source_sha256=track.source_sha256)
    if track.geometry_sha256:
        duplicates |= Q(geometry_sha256=track.geometry_sha256)
    similar = owned.exclude(pk=pk).only("title", "source_id", "started_at")
    same_track = similar.filter(duplicates)
    overlaps = ()
    if track.started_at is not None and track.ended_at is not None:
        overlaps = similar.exclude(duplicates).filter(
            started_at__lte=track.ended_at, ended_at__gte=track.started_at,
        )[:10]
    android_track = track.source_id.startswith(SOURCE_PREFIX)
    android_recording = None
    if android_track:
        try:
            android_recording = recording_details(track.original_gpx)
        except ValueError:
            pass
    return render(request, "tracks/detail.html", {
        "android_track": android_track,
        "android_recording": android_recording,
        "track": track,
        "hikes": Hike.objects.filter(owner=request.user, standard_track__owner=request.user).filter(
            Q(standard_track=track) | Q(visits__track=track, visits__confirmed=True),
        ).distinct(),
        "distance_km": track.distance_m / 1000,
        "original_distance_km": track.original_distance_m / 1000 if corrected else None,
        "editor_data": editor_data,
        "editor_error": editor_error,
        "marker": marker if corrected else None,
        "time_form": time_form,
        "has_point_times": any(point["time"] is not None for segment in original_segments for point in segment),
        "duration": divmod(track.duration_s // 60, 60) if track.duration_s is not None else None,
        "moving_time": divmod(track.moving_time_s // 60, 60) if track.moving_time_s is not None else None,
        "issues": [(ISSUE_LABELS.get(code, code), issue) for code, issue in track.quality_issues.items()],
        "same_track": same_track[:10],
        "overlaps": overlaps,
    })


@login_required
@require_safe
@never_cache
def original(request, pk):
    track = get_object_or_404(
        Track.objects.only("source_id", "original_gpx"), owner=request.user, pk=pk,
    )
    filename = track.source_id if track.source_id.startswith(SOURCE_PREFIX) else f"outdooractive-{track.source_id}"
    return FileResponse(
        BytesIO(track.original_gpx),
        as_attachment=True,
        filename=f"{filename}.gpx",
        content_type="application/gpx+xml",
    )
