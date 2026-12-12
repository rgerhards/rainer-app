"""Private training summaries and route data derived from archived TCX files."""
from calendar import monthrange
from datetime import date, timedelta
from io import BytesIO
from math import cos, radians

from cryptography.fernet import InvalidToken
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_safe
from PIL import Image, ImageDraw

from .archive_api import STREAMS, archive_key
from .archive_display import display_point
from .archive_sync import FIRST_SUPPORTED_DAY
from .google import Error, HealthError, data_cipher, decrypt
from .models import ArchiveMeasurement, ExerciseRoute, GoogleHealthConnection
from .tcx import parse_tcx


MAP_POINT_LIMIT = 4000


@sensitive_variables()
def month_rows(connection, month):
    if not connection.encrypted_archive_key:
        raise HealthError(Error.CONFIG)
    cipher = data_cipher()
    secret = decrypt(cipher, connection.encrypted_archive_key)
    days = {
        archive_key(secret, "day", day.isoformat()): day
        for day in (month.replace(day=n) for n in range(1, monthrange(month.year, month.month)[1] + 1))
    }
    records = ArchiveMeasurement.objects.filter(
        stream__connection=connection, stream__kind="exercise", day_key__in=days,
    ).select_related("route").defer("route__encrypted_tcx", "route__encrypted_identifier").annotate(
        has_file=Q(route__encrypted_tcx__isnull=False),
    )
    rows = []
    for record in records.iterator():
        row = display_point(STREAMS["exercise"], record, cipher)
        row.update(day=days[record.day_key], route=getattr(record, "route", None), has_file=record.has_file)
        rows.append(row)
    return sorted(rows, key=lambda row: (row["day"], row["started_at"], row["pk"]), reverse=True)


@login_required
@require_safe
@sensitive_variables()
def overview(request):
    connection = GoogleHealthConnection.objects.filter(owner=request.user, archive_authorized=True).first()
    if connection is None:
        return redirect("health:overview")
    current = timezone.localdate().replace(day=1)
    try:
        month = date.fromisoformat(request.GET.get("monat", "") + "-01")
    except ValueError:
        month = current
    month = min(current, max(month, FIRST_SUPPORTED_DAY))
    rows, error = [], ""
    try:
        rows = month_rows(connection, month)
    except HealthError as failure:
        error = str(failure)
    counts = ExerciseRoute.objects.filter(measurement__stream__connection=connection).aggregate(
        archived=Count("pk", filter=Q(encrypted_tcx__isnull=False)),
        pending=Count("pk", filter=Q(pending=True)),
        failed=Count("pk", filter=~Q(last_error="")),
    )
    return render(request, "health/training.html", {
        "connection": connection, "rows": rows, "month": month, "current": current,
        "has_route_maps": any(row["has_file"] for row in rows),
        "previous": month - timedelta(days=1) if month > FIRST_SUPPORTED_DAY else None,
        "following": month + timedelta(days=32) if month < current else None,
        "counts": counts, "error": error,
    })


@sensitive_variables()
def route_content(user, pk):
    route = get_object_or_404(
        ExerciseRoute.objects.only("encrypted_tcx"), measurement_id=pk, encrypted_tcx__isnull=False,
        measurement__stream__kind="exercise", measurement__stream__connection__owner=user,
        measurement__stream__connection__archive_authorized=True,
    )
    try:
        return data_cipher().decrypt(bytes(route.encrypted_tcx))
    except (InvalidToken, HealthError):
        raise Http404 from None


@login_required
@require_safe
@never_cache
@sensitive_variables()
def download(request, pk):
    response = HttpResponse(route_content(request.user, pk), content_type="application/tcx+xml")
    response.headers["Content-Disposition"] = f'attachment; filename="training-{pk}.tcx"'
    return response


@sensitive_variables()
def _route_segments(user, pk):
    try:
        segments = parse_tcx(route_content(user, pk))
    except HealthError:
        raise Http404 from None
    if not segments:
        raise Http404
    return segments


@login_required
@require_safe
@never_cache
@sensitive_variables()
def geometry(request, pk):
    segments = _route_segments(request.user, pk)
    point_count = sum(map(len, segments))
    if point_count > MAP_POINT_LIMIT:
        # Sample across the whole route, preserving its start, finish and segment breaks.
        selected = {i * (point_count - 1) // (MAP_POINT_LIMIT - 1) for i in range(MAP_POINT_LIMIT)}
        sampled = []
        offset = 0
        for segment in segments:
            kept = [point for index, point in enumerate(segment, offset) if index in selected]
            if kept:
                sampled.append(kept)
            offset += len(segment)
        segments = sampled
    return JsonResponse({"segments": segments, "sampled": point_count > MAP_POINT_LIMIT})


@sensitive_variables()
def sketch(segments):
    # Local equirectangular projection around the first longitude, also across 180°.
    origin = segments[0][0][1]
    points = [point for segment in segments for point in segment]
    low, high = min(p[0] for p in points), max(p[0] for p in points)
    factor = cos(radians((high + low) / 2))

    def east(lon):
        return ((lon - origin + 180) % 360 - 180) * factor

    left, right = min(east(p[1]) for p in points), max(east(p[1]) for p in points)
    scale = min(880 / max(right - left, 1e-8), 400 / max(high - low, 1e-8))

    def project(lat, lon):
        return round(480 + (east(lon) - (left + right) / 2) * scale), round(240 + ((high + low) / 2 - lat) * scale)

    image = Image.new("RGB", (960, 480), "#eaf4ef")
    draw = ImageDraw.Draw(image)
    for segment in segments:
        line = [project(*point) for point in segment]
        if len(line) > 1:
            draw.line(line, fill="#17685d", width=5, joint="curve")
        else:
            draw.circle(line[0], radius=3, fill="#17685d")
    for pos, color in ((segments[0][0], "#146759"), (segments[-1][-1], "#bd5428")):
        draw.circle(project(*pos), radius=10, fill=color, outline="white", width=3)
    result = BytesIO()
    image.save(result, "PNG")
    return result.getvalue()


@login_required
@require_safe
@never_cache
@sensitive_variables()
def preview(request, pk):
    return HttpResponse(sketch(_route_segments(request.user, pk)), content_type="image/png")
