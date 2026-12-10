from collections import Counter
from io import BytesIO

from django.apps import apps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, F, Q
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from .forms import VacationReviewForm
from .models import Vacation, VacationSource, VacationWorldMap
from .places import linked_tracks
from .world_map import map_for_owner


@login_required
@require_safe
def overview(request):
    owned = Vacation.objects.filter(source__owner=request.user)
    if apps.is_installed("tracks"):
        owned = owned.annotate(
            track_count=Count("track_assignments", filter=Q(track_assignments__track__owner=request.user)),
        )
    sort_options = [("newest", "Neueste zuerst"), ("oldest", "Älteste zuerst")]
    active_sort = "oldest" if request.GET.get("sort") == "oldest" else "newest"
    year, start_date = F("year"), F("start_date")
    if active_sort == "oldest":
        order = (year.asc(nulls_last=True), start_date.asc(nulls_last=True))
    else:
        order = (year.desc(nulls_last=True), start_date.desc(nulls_last=True))
    entries = list(owned.order_by(*order, "source_id", "first_line", "pk"))
    counts = Counter(entry.status for entry in entries)
    filters = [
        ("all", "Alle", len(entries)),
        *((status.value, status.label, counts[status]) for status in Vacation.Status),
    ]
    active_filter = request.GET.get("status", "all")
    if active_filter not in {value for value, _, _ in filters}:
        active_filter = "all"
    if active_filter != "all":
        entries = [entry for entry in entries if entry.status == active_filter]
    return render(request, "vacations/overview.html", {
        "entries": entries,
        "world_map": map_for_owner(request.user),
        "sources": VacationSource.objects.filter(owner=request.user).only("title").order_by("imported_at"),
        "filters": filters,
        "active_filter": active_filter,
        "sort_options": sort_options,
        "active_sort": active_sort,
    })


@login_required
@require_safe
@never_cache
def world_map_image(request, revision):
    snapshot = get_object_or_404(
        VacationWorldMap.objects.only("image"), owner=request.user, revision=revision, trip_count__gt=0,
    )
    return HttpResponse(bytes(snapshot.image), content_type="image/png")


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
def review(request, pk, additional=False):
    original_entry = get_object_or_404(Vacation.objects.select_related("source"), pk=pk, source__owner=request.user)
    entry = original_entry
    if additional:
        entry = Vacation(
            source=original_entry.source,
            first_line=original_entry.first_line,
            last_line=original_entry.last_line,
        )
    form = VacationReviewForm(request.POST if request.method == "POST" else None, instance=entry)
    if additional:
        form.fields["destination"].required = True
    if request.method == "POST" and form.is_valid():
        if additional:
            entry = _save_additional_entry(request, form)
        else:
            form.save()
            messages.success(request, "Reisevorschlag gespeichert.")
        return redirect(f"{reverse('vacations:overview')}#reise-{entry.pk}")
    track_assignments = [] if additional else linked_tracks(entry, request.user)
    return render(request, "vacations/review.html", {
        "entry": entry,
        "original_entry": original_entry,
        "additional": additional,
        "form": form,
        "track_assignments": track_assignments,
        "excerpt": "".join(entry.source.text.splitlines(keepends=True)[entry.first_line - 1:entry.last_line]),
    })


@transaction.atomic
def _save_additional_entry(request, form):
    entry = form.save(commit=False)
    VacationSource.objects.select_for_update().get(pk=entry.source_id)
    existing = Vacation.objects.filter(
        source_id=entry.source_id,
        first_line=entry.first_line,
        last_line=entry.last_line,
        **{field: form.cleaned_data[field] for field in form.fields if field != "status"},
    ).first()
    if existing is not None:
        messages.info(request, "Für diesen Quellabschnitt ist bereits eine Reise mit denselben Angaben gespeichert.")
        return existing
    entry.save()
    messages.success(request, "Weitere Reise aus dem Quellabschnitt gespeichert.")
    return entry


@login_required
@require_safe
def original(request, pk):
    source = get_object_or_404(VacationSource, pk=pk, owner=request.user)
    return FileResponse(
        BytesIO(source.text.encode("utf-8")),
        as_attachment=True,
        filename="urlaubschronik.txt",
        content_type="text/plain; charset=utf-8",
    )
