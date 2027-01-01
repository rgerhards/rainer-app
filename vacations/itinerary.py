from datetime import date, time

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.signing import Signer
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from .plan_access import editable_drafts
from .sharing import accessible_trips, can_edit
from .itinerary_forms import ItineraryForm, StageForm
from .models import AtlasEntry, Destination, Itinerary, PlanningDraft


def revision(item):
    if not item or not item.pk:
        return "new"
    values = [field.value_to_string(item) for field in item._meta.concrete_fields]
    return Signer(salt="vacations.itinerary").signature(repr(values))


@login_required
@require_POST
@transaction.atomic
def start_plan(request, trip):
    vacation = get_object_or_404(accessible_trips(request.user).select_for_update(of=("self",)), pk=trip)
    if not can_edit(vacation, request.user):
        raise Http404
    owner = vacation.source.owner
    draft = PlanningDraft.objects.filter(vacation=vacation, space__owner=owner).first()
    if not draft:
        space = Destination.objects.create(owner=owner, title=vacation.destination[:180] or "Reise")
        draft = PlanningDraft.objects.create(space=space, vacation=vacation)
    return redirect("vacations:itinerary", draft.pk)


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@transaction.atomic
def itinerary(request, pk):
    post = request.method == "POST"
    drafts = editable_drafts(request.user).select_related("space", "vacation")
    if post:
        drafts = drafts.select_for_update(of=("self",))
    draft = get_object_or_404(drafts, pk=pk)
    trip = draft.vacation
    owner = draft.space.owner_id == request.user.pk
    entries = draft.visible_entries() if owner or not trip else AtlasEntry.objects.none()
    if trip:
        entries = entries | AtlasEntry.objects.filter(
            Q(vacation=trip) | Q(pk__in=trip.atlas_links.values("entry_id"), destination__owner=trip.source.owner)
        )
    entries = entries.only("title", "kind", "latitude", "longitude", "source").order_by("title")
    plan = Itinerary.objects.filter(draft=draft).first()
    saved = bool(plan)
    if not plan:
        plan = Itinerary(draft=draft, start_date=trip and trip.start_date, end_date=trip and trip.end_date)
    data = request.POST if post else request.GET
    action = data.get("action")
    if post and action not in ("plan", "stage", "remove"):
        raise Http404
    stage = None
    if "stage" in data or action == "remove":
        key = data.get("stage", "")
        if not key.isascii() or not key.isdigit() or len(key) > 18:
            raise Http404
        stage = get_object_or_404(draft.stages, pk=key)
    plan_revision, stage_revision = revision(plan), revision(stage)
    if post and data.get("revision") != (plan_revision if action == "plan" else stage_revision):
        return HttpResponse("Der Plan wurde inzwischen bearbeitet. Bitte neu laden und Änderungen vergleichen.",
                            status=409, content_type="text/plain; charset=utf-8")
    if post and action == "remove":
        stage.delete()
        return redirect("vacations:itinerary", pk)
    stages = list(draft.stages.order_by("position", "pk"))
    initial = {} if stage else {"position": (stages[-1].position if stages else 0) + 1}
    if not stage and not post:
        initial.update(check_in=data.get("in"), check_out=data.get("out"))
    form = ItineraryForm(request.POST if post and action == "plan" else None, instance=plan)
    stop = StageForm(request.POST if post and action == "stage" else None, instance=stage, initial=initial)
    if post:
        active = form if action == "plan" else stop
        if active.is_valid():
            obj = active.save(commit=False)
            obj.draft = draft
            obj.save()
            return redirect("vacations:itinerary", pk)
    period = Period(request.GET)
    lower = upper = None
    if period.is_valid():
        lower, upper = period.cleaned_data["since"], period.cleaned_data["until"]
    def visible(start, end):
        if not (lower or upper):
            return True
        return bool(start and (not lower or end >= lower) and (not upper or start <= upper))

    route = [item for item in stages if visible(item.day, item.day) or visible(item.check_in, item.check_out or item.check_in)]
    # Filtering must not invent a shortcut over a hidden stop.
    for previous, current in zip(stages, stages[1:]):
        if previous.latitude is not None and current.latitude is not None:
            current.previous_id = previous.pk
    events = []
    for item in route:
        events.append((item.day or item.check_in, item.time, item.title, item))
    for day, title, place, number, detail in (
        (plan.start_date, "Anreise", plan.arrival_place, plan.arrival_flight_number, plan.arrival_details),
        (plan.end_date, "Abreise", plan.departure_place, plan.departure_flight_number, plan.departure_details),
    ):
        if visible(day, day) and (day or place or detail or (plan.flight and number)):
            events.append((day, time.min if title == "Anreise" else time.max,
                           " · ".join(filter(None, (title, place, number if plan.flight else "", detail))), None))
    events.sort(key=lambda row: (row[0] or date.max, row[1] or time.min))
    return render(request, "vacations/itinerary.html", {
        "plan_revision": plan_revision, "stage_revision": stage_revision,
        "draft": draft, "plan": plan, "saved": saved, "form": form, "stop": stop,
        "stage": stage, "stages": stages, "entries": entries, "owner": owner,
        "period": period, "events": events, "route": route, "filtered": bool(lower or upper),
        "gaps": plan.gaps(stages, include_vacation_stays=owner),
    })


class Period(forms.Form):
    since = forms.DateField(label="Von", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    until = forms.DateField(label="Bis", required=False, widget=forms.DateInput(attrs={"type": "date"}))

    def clean(self):
        data = super().clean()
        if data.get("since") and data.get("until") and data["since"] > data["until"]:
            raise forms.ValidationError("Das Ende des Abschnitts liegt vor seinem Beginn.")
        return data
