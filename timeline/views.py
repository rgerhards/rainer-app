import json

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Exists, F, OuterRef, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from .forms import TimelineSearch
from .inspect_google import SEGMENT_KINDS
from .maps import map_segments
from .models import TimelinePoint, TimelineRecord, TimelineSource
from .queries import records_in_period


MAP_POINT_LIMIT = 2000


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def overview(request):
    records = TimelineRecord.objects.filter(owner=request.user)
    filters_submitted = request.method == "POST"
    form = TimelineSearch(request.POST if filters_submitted else {})
    if form.is_valid():
        filters = form.cleaned_data
        records = records_in_period(records, filters["from_day"], filters["to_day"])
        if filters["kind"] not in {"", "all"}:
            records = records.filter(kind=filters["kind"])
        elif not filters["kind"]:
            records = records.filter(kind__in=SEGMENT_KINDS)
        if filters["place"]:
            records = records.filter(
                Q(payload__visit__topCandidate__placeId__iexact=filters["place"])
                | Q(payload__visit__topCandidate__semanticType__iexact=filters["place"])
            )
        if filters["latitude"] is not None:
            latitude, longitude = float(filters["latitude"]), float(filters["longitude"])
            accuracy = float(filters["accuracy"] or 0.01)
            west, east = longitude - accuracy, longitude + accuracy
            longitude_filter = Q(longitude__range=(west, east))
            if west < -180:
                longitude_filter |= Q(longitude__gte=west + 360)
            elif east > 180:
                longitude_filter |= Q(longitude__lte=east - 360)
            points = TimelinePoint.objects.filter(
                longitude_filter, record=OuterRef("pk"), latitude__range=(latitude - accuracy, latitude + accuracy),
            )
            records = records.filter(Exists(points))
    else:
        records = records.none()
    page_number = request.POST.get("seite")
    page = Paginator(records.order_by(F("started_at").desc(nulls_last=True), "-pk"), 25).get_page(page_number)
    return render(request, "timeline/overview.html", {
        "form": form, "page": page,
        "sources": TimelineSource.objects.filter(owner=request.user).defer("original").order_by("-imported_at")[:10],
    })


@login_required
@require_safe
@never_cache
def detail(request, pk):
    records = TimelineRecord.objects.filter(owner=request.user)
    record = get_object_or_404(records, pk=pk)
    candidates = records.none()
    if record.started_at is not None and record.ended_at is not None:
        candidates = records.filter(
            kind=record.kind, started_at=record.started_at, ended_at=record.ended_at,
        ).exclude(pk=record.pk).order_by("pk")
    occurrence_page = Paginator(
        record.occurrences.filter(source__owner=request.user).order_by("source_id", "section", "ordinal"), 25,
    ).get_page(request.GET.get("quelle"))
    point_rows = record.points.order_by("ordinal")
    points = Paginator(point_rows, 50).get_page(request.GET.get("punkte"))
    map_is_paginated = points.paginator.count > MAP_POINT_LIMIT
    map_rows = points.object_list if map_is_paginated else point_rows
    return render(request, "timeline/detail.html", {
        "record": record, "points": points, "occurrence_page": occurrence_page,
        "map_segments": map_segments(record.kind, map_rows), "map_is_paginated": map_is_paginated,
        "candidates": candidates[:25],
        "payload": json.dumps(record.payload, ensure_ascii=False, indent=2),
    })


@login_required
@require_safe
@never_cache
def original(request, pk):
    sources = TimelineSource.objects.filter(owner=request.user)
    if request.method == "HEAD":
        sources = sources.defer("original")
    source = get_object_or_404(sources, pk=pk)
    headers = {
        "Content-Disposition": f'attachment; filename="Zeitachse-{source.pk}.json"',
        "Content-Length": source.inspection["bytes"],
    }
    content = b"" if request.method == "HEAD" else bytes(source.original)
    return HttpResponse(content, content_type="application/json", headers=headers)
