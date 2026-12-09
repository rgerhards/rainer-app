from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from .models import Track, TrackVacationAssignment
from .vacation_forms import TrackVacationForm
from .vacation_links import available_vacations, vacation_suggestions


DECISION_MESSAGES = {
    "assign": "Urlaubszuordnung bestätigt.",
    "none": "Als Track ohne Urlaub gespeichert.",
    "reset": "Urlaubszuordnung wieder zur Prüfung geöffnet.",
}


@transaction.atomic
def _save_decision(tracks, vacations, pk, decision, vacation_id):
    track = get_object_or_404(tracks.select_for_update(), pk=pk)
    if decision == "reset":
        TrackVacationAssignment.objects.filter(track=track).delete()
        return True

    vacation = None
    if decision == "assign":
        vacation = vacations.filter(pk=vacation_id).select_for_update(of=("self",)).first()
        if vacation is None:
            return False
    TrackVacationAssignment.objects.update_or_create(
        track=track, defaults={"vacation": vacation, "automatic": False},
    )
    return True


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
def review_link(request, pk):
    tracks = Track.objects.filter(owner=request.user).only("title", "started_at", "ended_at")
    track = get_object_or_404(tracks, pk=pk)
    vacations = available_vacations(request.user)
    assignment = (
        TrackVacationAssignment.objects.filter(track=track)
        .filter(Q(vacation__source__owner=request.user) | Q(vacation__isnull=True))
        .select_related("vacation")
        .first()
    )
    initial = {"vacation": assignment.vacation_id} if assignment else None
    form = TrackVacationForm(vacations=vacations, initial=initial)
    if request.method == "POST":
        decision = request.POST.get("decision")
        if decision not in DECISION_MESSAGES:
            return HttpResponseBadRequest("Unbekannte Aktion.")

        vacation_id = None
        if decision == "assign":
            form = TrackVacationForm(request.POST, vacations=vacations)
            if form.is_valid():
                vacation_id = form.cleaned_data["vacation"].pk

        if decision != "assign" or vacation_id is not None:
            if _save_decision(tracks, vacations, pk, decision, vacation_id):
                messages.success(request, DECISION_MESSAGES[decision])
                return redirect("tracks:vacation-link", pk=pk)
            form.add_error("vacation", "Die ausgewählte Reise steht nicht mehr für die Zuordnung zur Verfügung.")

    return render(request, "tracks/vacation_link.html", {
        "track": track,
        "assignment": assignment,
        "form": form,
        "suggestions": vacation_suggestions(vacations, track.started_at, track.ended_at) if assignment is None else [],
    })
