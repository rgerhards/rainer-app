from collections import Counter
from datetime import date

from django import forms
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Prefetch, Q
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.timezone import localdate
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .hike_matching import suggestions
from .models import Hike, HikePhoto, HikeVisit, Track, TrackVacationAssignment
from .vacation_links import available_vacations
from core.modules import module_active


class HikeForm(forms.ModelForm):
    class Meta:
        model = Hike
        fields = ["name", "description", "variants", "memories"]
        widgets = {key: forms.Textarea(attrs={"rows": 4}) for key in fields[1:]}


def _owned(user):
    return Hike.objects.filter(owner=user, standard_track__owner=user).order_by("name", "pk")


@login_required
@require_safe
def hikes(request):
    return render(request, "tracks/hikes.html", {"hikes": _owned(request.user)})


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def new(request, pk):
    tracks = Track.objects.filter(owner=request.user).only("title", "started_at")
    if request.method == "POST":
        tracks = tracks.select_for_update()
    track = get_object_or_404(tracks, pk=pk)
    owned = _owned(request.user)
    current = owned.filter(standard_track=track).first()
    if current:
        return redirect("tracks:hike", pk=current.pk)
    mode = request.POST.get("mode", "create")
    form = HikeForm(request.POST if request.method == "POST" else None, initial={"name": track.title})
    form.fields["existing"] = forms.ModelChoiceField(
        queryset=owned, label="Wanderung", required=mode == "assign",
    )
    if mode == "assign":
        for key in HikeForm.Meta.fields:
            form.fields[key].required = False
    if form.is_valid():
        if mode == "assign":
            hike = form.cleaned_data["existing"]
        else:
            hike = form.save(commit=False)
            hike.owner = request.user
            hike.standard_track = track
            hike.save()
        HikeVisit.objects.update_or_create(hike=hike, track=track, defaults={"confirmed": True})
        return redirect("tracks:hike", pk=hike.pk)
    return render(request, "tracks/hike_form.html", {"track": track, "form": form, "mode": mode})


@login_required
@require_http_methods(["GET", "POST"])
def edit(request, pk):
    hike = get_object_or_404(_owned(request.user), pk=pk)
    form = HikeForm(request.POST if request.method == "POST" else None, instance=hike)
    if form.is_valid():
        form.save()
        return redirect("tracks:hike", pk=pk)
    return render(request, "tracks/hike_form.html", {"hike": hike, "form": form})


def _key(track, day):
    return f"t{track.pk}" if track else f"d{day.isoformat()}"


def _decisions(hike):
    rows = hike.visits.filter(Q(track__owner=hike.owner_id) | Q(track=None)).select_related("track")
    if not module_active(hike.owner, "timeline"):
        rows = rows.exclude(track=None)
    return {_key(row.track, row.timeline_day): row for row in rows.defer("track__original_gpx", "track__segments")}


def _candidates(hike, decisions):
    for match in suggestions(hike.standard_track):
        key = _key(match["track"], match["day"])
        if key not in decisions:
            yield dict(match, key=key)


def _duration(seconds):
    hours, minutes = divmod(round(seconds / 60), 60)
    return f"{hours}:{minutes:02d} h"


@login_required
@require_safe
def detail(request, pk):
    owned = _owned(request.user).select_related("standard_track").defer("standard_track__original_gpx")
    hike = get_object_or_404(owned.prefetch_related(Prefetch("photos", queryset=HikePhoto.objects.defer("image"))), pk=pk)
    decisions = _decisions(hike)
    vacations = available_vacations(request.user)
    if not module_active(request.user, "vacations"):
        vacations = vacations.none()
    assignments = TrackVacationAssignment.objects.filter(
        track_id__in=[v.track_id for v in decisions.values() if v.track_id], vacation__in=vacations,
    ).select_related("vacation")
    links = {a.track_id: a.vacation for a in assignments}
    visits, times, rejected = [], [], []
    seasons = Counter()
    for key, visit in decisions.items():
        track = visit.track
        day = localdate(track.started_at) if track and track.started_at else visit.timeline_day
        if not visit.confirmed:
            rejected.append(dict(track=track, day=day, key=key))
            continue
        vacation = links.get(visit.track_id)
        if not track:
            matches = list(vacations.filter(start_date__lte=day, end_date__gte=day)[:2])
            if len(matches) == 1:
                vacation = matches[0]
        if day:
            seasons[("Winter", "Frühling", "Sommer", "Herbst")[day.month % 12 // 3]] += 1
        duration = ""
        if track and track.moving_time_s is not None:
            times.append(track.moving_time_s)
            duration = _duration(track.moving_time_s)
        visits.append(dict(track=track, day=day, key=key, notes=visit.notes, vacation=vacation, duration=duration))
    visits.sort(key=lambda v: v["day"] or date.min, reverse=True)
    return render(request, "tracks/hike_detail.html", {
        "hike": hike, "route_segments": hike.standard_track.segments, "visits": visits,
        "candidates": list(_candidates(hike, decisions)), "count": len(visits), "rejected": rejected,
        "seasons": ", ".join(f"{name} ({n})" for name, n in seasons.items()),
        "walking_times": " – ".join(_duration(t) for t in sorted({min(times), max(times)})) if times else "",
    })


@login_required
@require_POST
@transaction.atomic
def decide(request, pk):
    hike = get_object_or_404(_owned(request.user).select_for_update(), pk=pk)
    key, action = request.POST.get("key"), request.POST.get("action")
    decisions = _decisions(hike)
    visit = decisions.get(key)
    if action in ("confirm", "reject") and not visit:
        match = next((m for m in _candidates(hike, decisions) if m["key"] == key), None)
        if not match:
            return HttpResponseBadRequest("Dieser Vorschlag ist nicht mehr verfügbar.")
        hike.visits.create(track=match["track"], timeline_day=None if match["track"] else match["day"],
                           confirmed=action == "confirm")
    elif visit and visit.confirmed and action == "save":
        visit.notes = request.POST.get("notes", "").strip()
        visit.save(update_fields=["notes"])
    elif visit and action == "remove" and visit.track_id != hike.standard_track_id:
        visit.delete()
    else:
        return HttpResponseBadRequest("Ungültige Zuordnung.")
    return redirect("tracks:hike", pk=pk)
