from datetime import date, timedelta
import json

from django.apps import apps
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Exists, F, OuterRef, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_GET, require_http_methods, require_safe

from core.home_week import FIRST_HOME_DAY, LAST_HOME_DAY, home_week
from core.modules import active_modules, module_active

from .day_events import day_events
from .forms import FIRST_MAP_DAY, LAST_MAP_DAY, TimelineDay, TimelineMonth, TimelineSearch
from .health_fallback import latest_health_day
from .inspect_google import SEGMENT_KINDS
from .location_diary import latest_diary_day
from .location_measurements import day_measurements
from .location_rests import day_rests, has_day_rests, latest_rest_day
from .maps import map_segments, mixed_day_map, previous_drawable_day
from .models import Flight, TimelinePoint, TimelineRecord, TimelineSource
from .queries import latest_map_day, records_in_period
from .routing_comparison import compare_day, diary_router_enabled, routing_bases, selected_diary_router
from .track_fallback import latest_track_day


MAP_POINT_LIMIT = 2000


@sensitive_variables()
def _default_day(owner, today, flights_enabled=True, *, diary_router="osrm"):
    google_day = latest_map_day(owner)
    fallback_days = [latest_track_day(owner), latest_diary_day(owner), latest_rest_day(owner)]
    if flights_enabled:
        fallback_days.append(Flight.objects.filter(owner=owner).order_by("-day").values_list("day", flat=True).first())
    if module_active(owner, "health"):
        fallback_days.append(latest_health_day(owner))
    fallback_day = max((day for day in fallback_days if day and FIRST_MAP_DAY <= day <= LAST_MAP_DAY), default=None)
    if not google_day or not FIRST_MAP_DAY <= google_day <= LAST_MAP_DAY or (fallback_day and fallback_day > google_day):
        return fallback_day or today, None

    segments, limited, legend = mixed_day_map(
        owner, google_day, flights_enabled=flights_enabled, diary_router=diary_router,
    )
    if segments or limited:
        return google_day, (segments, limited, legend)

    previous = previous_drawable_day(owner, google_day)
    if previous and previous >= FIRST_MAP_DAY and (not fallback_day or previous >= fallback_day):
        return previous, None
    return fallback_day or today, None


def _day_trip(owner, day, requested):
    if not module_active(owner, "vacations"):
        return None, False
    from vacations.models import Vacation

    trips = Vacation.objects.filter(source__owner=owner).exclude(status__in=(Vacation.Status.DUPLICATE, Vacation.Status.NOTE))
    trips = trips.only("destination", "start_date", "end_date").filter(start_date__lte=day).filter(
        Q(end_date__gte=day) | Q(start_date=day, end_date__isnull=True),
    )
    if requested and requested.isascii() and requested.isdecimal() and len(requested) <= 18:
        trip = trips.filter(pk=int(requested)).first()
        if trip is not None:
            return trip, True
    return trips.order_by("-start_date", "-pk").first(), False


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
@sensitive_variables()
def overview(request):
    if request.method == "POST":
        if "diary_router" in request.POST:
            if not diary_router_enabled(request.user):
                raise Http404
            router = request.POST["diary_router"]
            if router not in ("osrm", "valhalla"):
                return HttpResponse(status=400)
            request.session["diary_router"] = router
            query = request.GET.copy()
            query.pop("vergleich", None)
            url = request.path + ("?" + query.urlencode() if query else "")
            return redirect(url + "#timeline-map-panel")
        if request.POST.get("flight_mode") in ("on", "off"):
            request.session["timeline_flights"] = request.POST["flight_mode"] == "on"
            return redirect(request.get_full_path() + "#flight-mode")
        return _records(request)

    flights_enabled = request.session.get("timeline_flights", True)
    diary_router = selected_diary_router(request)
    today = timezone.localdate()
    day_form = TimelineDay(request.GET if "tag" in request.GET else None)
    month_submitted = "monat" in request.GET or "jahr" in request.GET
    month_form = TimelineMonth(request.GET if month_submitted else None)
    day = None
    if day_form.is_bound and day_form.is_valid():
        day = day_form.cleaned_data["tag"]
    if month_form.is_bound and month_form.is_valid():
        day = date(month_form.cleaned_data["jahr"], month_form.cleaned_data["monat"], 1)
    selected_geometry = None
    if day is None:
        day, selected_geometry = _default_day(request.user, today, flights_enabled, diary_router=diary_router)
    segments, limited, source_legend = selected_geometry or mixed_day_map(
        request.user, day, flights_enabled=flights_enabled, diary_router=diary_router,
    )
    if not day_form.is_bound:
        day_form = TimelineDay(initial={"tag": day})
    if not month_form.is_bound:
        month_form = TimelineMonth(initial={"jahr": day.year, "monat": day.month})
    rest_phases = day_rests(request.user, day)
    if "lunch" in settings.APP_MODULES and any(phase["poi_id"] for phase in rest_phases):
        from lunch.wifi_places import read_places

        known = {str(place["poi"]) for place in read_places(request.account)[1]}
        for phase in rest_phases:
            if phase["poi_id"] in known:
                phase["place_url"] = reverse("timeline:wifi_place_edit", args=[phase["poi_id"]])
    wifi_visits = [
        {"point": phase["poi_coordinates"], "name": phase["place"], "area": phase["poi_area"],
         "start": phase["start"].strftime("%H:%M:%S %Z"), "end": phase["end"].strftime("%H:%M:%S %Z")}
        for phase in rest_phases if phase["poi_coordinates"] is not None
    ]
    flight_vacations_enabled = module_active(request.user, "vacations")
    flights = Flight.objects.filter(owner=request.user, day=day).defer("samples").order_by("started_at", "pk")
    if flight_vacations_enabled:
        flights = flights.select_related("vacation__source").defer("vacation__source__text")
    trip, from_trip = _day_trip(request.user, day, request.GET.get("reise"))
    trip_url = f"{reverse('vacations:detail', args=[trip.pk])}?tag={day.isoformat()}#reisetage" if trip else ""
    events, events_limited = day_events(request.user, day, segments, source_legend, rest_phases, flights)
    monday = day - timedelta(days=day.weekday())
    week = [monday + timedelta(days=index) for index in range(7)]
    keys = {module.key for module in active_modules(request.user)}
    distances = home_week(request, today, day, keys, day_only=True) if (
        FIRST_HOME_DAY <= day <= LAST_HOME_DAY
    ) else None
    diary = next((source for source in source_legend if source["key"] == "diary"), None)
    comparison_url = (
        f"{reverse('timeline:routing_comparison')}?tag={day.isoformat()}"
        if diary and diary["segments"] and routing_bases() else ""
    )
    response = render(request, "timeline/day.html", {
        "day": day, "today": today, "day_form": day_form, "month_form": month_form,
        "previous_day": day - timedelta(days=1) if day > FIRST_MAP_DAY else None,
        "next_day": day + timedelta(days=1) if day < LAST_MAP_DAY else None,
        "week_days": [(value, FIRST_MAP_DAY <= value <= LAST_MAP_DAY) for value in week],
        "previous_week": max(FIRST_MAP_DAY, day - timedelta(days=7)) if monday > FIRST_MAP_DAY else None,
        "next_week": min(LAST_MAP_DAY, day + timedelta(days=7)) if week[-1] < LAST_MAP_DAY else None,
        "distance_summary": distances["summaries"][1] if distances else None,
        "distance_limited": distances and distances["hike_missing"],
        "events": events, "events_limited": events_limited,
        "trip": trip, "trip_url": trip_url, "from_trip": from_trip,
        "map_segments": segments, "map_is_limited": limited,
        "map_sources": source_legend,
        "flights_enabled": flights_enabled,
        "flights": flights,
        "flight_vacations_enabled": flight_vacations_enabled,
        "rest_phases": rest_phases,
        "wifi_visits": wifi_visits,
        "has_wifi_stays": any(phase["wifi"] for phase in rest_phases),
        "has_doze_phases": any(phase["doze"] for phase in rest_phases),
        "has_light_doze_phases": any(phase["light_doze"] for phase in rest_phases),
        "has_pause_phases": any(not phase["light_doze"] for phase in rest_phases),
        "has_measurements_page": apps.is_installed("lunch"),
        "diary": diary,
        "diary_router_enabled": diary_router_enabled(request.user),
        "diary_router": diary_router,
        "diary_router_pending": bool(diary and diary.get("routingPending")),
        "routing_comparison_url": comparison_url,
    })
    if "health" in keys:
        response["X-Rainer-Private"] = "1"
    return response


@login_required
@require_GET
@never_cache
@sensitive_variables()
def routing_comparison(request):
    day_form = TimelineDay(request.GET)
    if not day_form.is_valid() or not routing_bases():
        raise Http404
    result = compare_day(
        request.user, day_form.cleaned_data["tag"],
        flights_enabled=request.session.get("timeline_flights", True), provider_seconds=8,
    )
    if result is None:
        raise Http404
    response = JsonResponse(result)
    response["X-Rainer-Private"] = "1"
    return response


@login_required
@require_safe
@never_cache
@sensitive_variables()
def measurements(request):
    if not apps.is_installed("lunch"):
        raise Http404
    day_form = TimelineDay(request.GET)
    if not day_form.is_valid():
        raise Http404
    day = day_form.cleaned_data["tag"]
    return render(request, "timeline/measurement_day.html", {
        "day": day,
        "has_rest_phases": has_day_rests(request.user, day),
        "measurements": day_measurements(request.user, day, request.GET.get("messseite")),
    })


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def records(request):
    return _records(request)


def _records(request):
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
    return render(request, "timeline/records.html", {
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
