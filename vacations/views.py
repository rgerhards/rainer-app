from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
from urllib.parse import urlencode

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Exists, F, OuterRef, Q, Subquery
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe
from core.modules import module_active

from .atlas_forms import QuickLinkForm
from .forms import VacationCreateForm, VacationReviewForm
from .models import (
    AtlasLink, PlanningDraft, Stay, Vacation, VacationComment, VacationPhoto, VacationShare, VacationSource, VacationWorldMap,
)
from .places import linked_tracks
from .sharing import accessible_trips
from .world_map import land_outline, overview_map


@login_required
@require_safe
@never_cache
def overview(request):
    trips = Vacation.objects.filter(source__owner=request.user)
    receipt = VacationShare.objects.filter(vacation_id=OuterRef("pk"), recipient=request.user)
    received = accessible_trips(request.user).exclude(source__owner=request.user).select_related(
        "source__owner",
    ).annotate(received_role_key=Subquery(receipt.values("role")[:1]))
    active_filter = request.GET.get("status", "all")
    if active_filter not in Vacation.Status.values:
        active_filter = "all"
    active_sort = "oldest" if request.GET.get("sort") == "oldest" else "newest"
    own_years = set(trips.order_by().values_list("year", flat=True).distinct())
    shared_years = set(received.order_by().values_list("year", flat=True).distinct())
    years = sorted(own_years | shared_years, key=lambda year: (year is None, -(year or 0)))
    year_options = [(str(year), year) if year is not None else ("unknown", "Ohne Jahr") for year in years]
    archive = trips
    active_year = request.GET.get("year", "")
    if active_year == "unknown":
        archive = archive.filter(year__isnull=True)
        received = received.filter(year__isnull=True)
    elif active_year in {value for value, _ in year_options}:
        archive = archive.filter(year=int(active_year))
        received = received.filter(year=int(active_year))
    else:
        active_year = ""
    search = request.GET.get("q", "").strip()[:250]
    if search:
        accommodations = Stay.objects.filter(
            vacation_id=OuterRef("pk"), accommodation__owner=request.user,
        ).filter(Q(accommodation__name__icontains=search) | Q(accommodation__location__icontains=search))
        archive = archive.filter(Q(destination__icontains=search) | Q(hotel__icontains=search) | Exists(accommodations))
        received = received.filter(destination__icontains=search)
    counts = Counter(dict(
        archive.order_by().values("status").annotate(total=Count("pk")).values_list("status", "total")
    ))
    visible = archive.filter(status=active_filter) if active_filter != "all" else archive

    cover = VacationPhoto.objects.filter(vacation_id=OuterRef("pk")).order_by("-is_cover", "slot")
    latest_trip = trips.filter(
        status__in=(Vacation.Status.CONFIRMED, Vacation.Status.PENDING),
        start_date__lte=timezone.localdate(),
    ).only("start_date", "end_date", "destination").annotate(
        cover_photo_id=Subquery(cover.values("pk")[:1]),
    ).order_by("-start_date", "-pk").first()
    visible = visible.only("year", "start_date", "end_date", "period", "destination", "hotel", "status").annotate(
        cover_photo_id=Subquery(cover.values("pk")[:1]),
    )
    if module_active(request.user, "tracks"):
        visible = visible.annotate(
            track_count=Count("track_assignments", filter=Q(track_assignments__track__owner=request.user)),
        )
    year, start_date = F("year"), F("start_date")
    if active_sort == "oldest":
        order = (year.asc(nulls_last=True), start_date.asc(nulls_last=True))
    else:
        order = (year.desc(nulls_last=True), start_date.desc(nulls_last=True))
    entries = list(visible.prefetch_related("shares__recipient").order_by(*order, "source_id", "first_line", "pk"))
    received = list(received.order_by(*order, "pk"))
    for entry in received:
        entry.received_role = VacationShare.Role(entry.received_role_key).label
    def archive_url(sort, status, *, query=search, selected_year=active_year):
        parameters = [("sort", sort)]
        if status != "all":
            parameters.append(("status", status))
        if query:
            parameters.append(("q", query))
        if selected_year:
            parameters.append(("year", selected_year))
        return f"{reverse('vacations:overview')}?{urlencode(parameters)}"

    filters = [("all", "Alle", sum(counts.values()), archive_url(active_sort, "all"))]
    filters.extend((status.value, status.label, counts[status], archive_url(active_sort, status))
                   for status in Vacation.Status)
    world_map, world_map_places = overview_map(request.user)
    return render(request, "vacations/overview.html", {
        "quick": QuickLinkForm(overview_user=request.user),
        "entries": entries,
        "received": received,
        "purchases_enabled": module_active(request.user, "purchases"),
        "latest_trip": latest_trip,
        "world_map": world_map,
        "world_map_places": world_map_places,
        "land_outline": land_outline(),
        "sources": VacationSource.objects.filter(owner=request.user, manual=False).only("title").order_by("imported_at"),
        "has_entries": bool(own_years),
        "has_received_trips": bool(shared_years),
        "filters": filters,
        "active_filter": active_filter,
        "sort_options": [
            (value, label, archive_url(value, active_filter))
            for value, label in (("newest", "Neueste zuerst"), ("oldest", "Älteste zuerst"))
        ],
        "active_sort": active_sort,
        "year_options": year_options,
        "active_year": active_year,
        "search": search,
        "review_count": trips.filter(status=Vacation.Status.PENDING).count(),
        "review_url": archive_url(active_sort, Vacation.Status.PENDING, query="", selected_year=""),
    })


@transaction.atomic
def _save_manual_entry(owner, form, *, draft=None):
    data = form.cleaned_data
    latitude, longitude = data["latitude"], data["longitude"]
    picked = latitude is not None and longitude is not None
    coordinates = f"{latitude:.6f}, {longitude:.6f}" if picked else ""
    details = (
        ("Reiseziel", data["destination"]),
        ("Beginn", data["start_date"].isoformat() if data["start_date"] else ""),
        ("Ende", data["end_date"].isoformat() if data["end_date"] else ""),
        ("Unterkunft", data["hotel"]),
        ("Koordinaten", coordinates),
    )
    text = "\n".join(f"{label}: {value}" for label, value in details)
    # A repeat submission returns the same entry. The structured input keeps
    # field boundaries unambiguous when a value contains a line break.
    # Imported hashes are hexadecimal. This prefix preserves the existing unique constraint.
    fingerprint = (*details, ("Notizen", f"\n{data['notes']}"))
    if draft is not None:
        fingerprint = (*fingerprint, ("Planungsentwurf", draft.pk))
    checksum = "m:" + sha256(json.dumps(fingerprint, ensure_ascii=False).encode("utf-8")).hexdigest()[:62]
    source, created = VacationSource.objects.get_or_create(
        owner=owner, manual=True, checksum=checksum, defaults={"title": "Manuelle Erfassung", "text": text},
    )
    if not created:
        entry = source.entries.first()
        if entry:
            return entry

    entry = form.save(commit=False)
    entry.source = source
    entry.first_line = 1
    entry.last_line = len(text.splitlines())
    entry.year = entry.start_date.year if entry.start_date else None
    entry.notes = ""
    entry.status = Vacation.Status.CONFIRMED
    entry.save()
    if data["notes"].strip():
        entry.comments.create(author=owner, kind=VacationComment.Kind.NOTE, text=data["notes"])
    if picked:
        entry.stops.create(name=entry.destination[:160], latitude=latitude, longitude=longitude)
    return entry


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
@transaction.atomic
def create(request):
    saving = request.method == "POST"
    draft_id = request.GET.get("draft")
    draft = None
    initial = None
    if draft_id is not None:
        if not draft_id.isascii() or not draft_id.isdigit() or len(draft_id) > 18:
            raise Http404
        drafts = PlanningDraft.objects.filter(space__owner=request.user).filter(
            Q(guide__isnull=True) | Q(guide__owner=request.user)
        )
        if saving:
            drafts = drafts.select_for_update(of=("self",))
        draft = get_object_or_404(drafts.select_related("space"), pk=int(draft_id))
        if draft.vacation_id:
            if not Vacation.objects.filter(pk=draft.vacation_id, source__owner=request.user).exists():
                raise Http404
            return redirect("vacations:atlas_plan", trip=draft.vacation_id)
        initial = {"destination": draft.space.title}
        if hasattr(draft, "itinerary"):
            initial.update(start_date=draft.itinerary.start_date, end_date=draft.itinerary.end_date)
    form = VacationCreateForm(request.POST if saving else None, initial=initial)
    if draft:
        writers = list(draft.shares.filter(role="write", recipient__is_active=True)
                       .values_list("recipient_id", "recipient__username"))
        form.fields["participants"] = forms.MultipleChoiceField(
            required=False, widget=forms.CheckboxSelectMultiple, choices=writers,
            initial=[user_id for user_id, _ in writers],
        )
        form.fields["links"] = forms.MultipleChoiceField(
            label="Im Reiseplan verknüpfen", required=False, widget=forms.CheckboxSelectMultiple,
            choices=list(draft.visible_entries().order_by("title").values_list("pk", "title")),
        )
    if saving and form.is_valid():
        entry = _save_manual_entry(request.user, form, draft=draft)
        messages.success(request, "Reise gespeichert.")
        if draft:
            AtlasLink.objects.bulk_create([
                AtlasLink(entry_id=int(pk), vacation=entry) for pk in set(form.cleaned_data["links"])
            ])
            entry.atlas_destinations.add(draft.space_id)
            if draft.guide_id:
                entry.atlas_destinations.add(draft.guide_id)
            for person_id in form.cleaned_data["participants"]:
                entry.participants.get_or_create(person_id=person_id)
                entry.shares.get_or_create(recipient_id=person_id, defaults={"role": VacationShare.Role.WRITE})
            draft.vacation = entry
            draft.save(update_fields=["vacation"])
            return redirect("vacations:atlas_plan", trip=entry.pk)
        return redirect("vacations:detail", pk=entry.pk)
    return render(request, "vacations/create.html", {"form": form, "draft": draft})


@login_required
@require_safe
@never_cache
def world_map_image(request, revision):
    maps = VacationWorldMap.objects.only("image")
    if not module_active(request.user, "tracks"):
        maps = maps.filter(track_count=0)
    snapshot = get_object_or_404(
        maps, owner=request.user, revision=revision, trip_count__gt=0,
    )
    return HttpResponse(bytes(snapshot.image), content_type="image/png")


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
@transaction.atomic
def review(request, pk, additional=False):
    trips = Vacation.objects.select_related("source")
    if request.method == "POST":
        trips = trips.select_for_update(of=("self",))
    original_entry = get_object_or_404(trips, pk=pk, source__owner=request.user)
    entry = original_entry
    if additional and original_entry.source.manual:
        raise Http404
    if additional:
        entry = Vacation(
            source=original_entry.source,
            first_line=original_entry.first_line,
            last_line=original_entry.last_line,
        )
    version = entry.version
    form = VacationReviewForm(
        request.POST if request.method == "POST" else None, instance=entry, initial={"version": version},
    )
    if additional:
        form.fields["destination"].required = True
    conflict = False
    if request.method == "POST" and form.is_valid():
        if additional:
            entry = _save_additional_entry(request, form)
        elif form.cleaned_data["version"] != version and (
            form.cleaned_data["version"] is not None or entry.shares.exists()
        ):
            conflict = True
            form.add_error(None, "Die Reise wurde inzwischen geändert. Öffne die aktuellen Reiseangaben in einem zweiten Tab und vergleiche sie mit deinem Entwurf.")
            form.data = form.data.copy()
            form.data["version"] = version
        else:
            entry.version += 1
            if "destination" in form.changed_data:
                entry.title_version += 1
            if {"start_date", "end_date"}.intersection(form.changed_data):
                entry.dates_version += 1
            entry.save()
            messages.success(request, "Reisevorschlag gespeichert.")
        if not conflict:
            return redirect(f"{reverse('vacations:overview')}#reise-{entry.pk}")
    track_assignments = [] if additional or not module_active(request.user, "tracks") else linked_tracks(entry, request.user)
    return render(request, "vacations/review.html", {
        "entry": entry,
        "original_entry": original_entry,
        "additional": additional,
        "has_shares": not additional and entry.shares.exists(),
        "form": form,
        "track_assignments": track_assignments,
        "excerpt": "".join(entry.source.text.splitlines(keepends=True)[entry.first_line - 1:entry.last_line]),
    }, status=409 if conflict else 200)


@transaction.atomic
def _save_additional_entry(request, form):
    entry = form.save(commit=False)
    VacationSource.objects.select_for_update().get(pk=entry.source_id)
    existing = Vacation.objects.filter(
        source_id=entry.source_id,
        first_line=entry.first_line,
        last_line=entry.last_line,
        **{field: form.cleaned_data[field] for field in form.fields if field not in ("status", "version")},
    ).first()
    if existing is not None:
        messages.info(request, "Für diesen Quellabschnitt ist bereits eine Reise mit denselben Angaben gespeichert.")
        return existing
    entry.save()
    messages.success(request, "Weitere Reise aus dem Quellabschnitt gespeichert.")
    return entry


@login_required
@require_safe
@never_cache
def original(request, pk):
    source = get_object_or_404(VacationSource, pk=pk, owner=request.user)
    return FileResponse(
        BytesIO(source.text.encode("utf-8")),
        as_attachment=True,
        filename="manuelle-reise.txt" if source.manual else "urlaubschronik.txt",
        content_type="text/plain; charset=utf-8",
    )
