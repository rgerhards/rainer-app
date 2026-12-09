from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .forms import LunchEntryForm
from .history import repeated_meals
from .models import LunchEntry


HISTORY_FILTERS = {
    "alle": "Alle Einträge",
    "lange-nicht": "Lange nicht mehr gehabt",
    "wochenende": "Häufig am Wochenende",
    "werktage": "Häufig unter der Woche",
}


def _render_overview(request, form):
    entries = LunchEntry.objects.filter(owner=request.user)
    active_filter = request.GET.get("ansicht", "alle")
    if active_filter not in HISTORY_FILTERS:
        active_filter = "alle"
    history = entries if active_filter == "alle" else repeated_meals(entries, active_filter)
    return render(request, "lunch/overview.html", {
        "form": form,
        "today_entry": entries.filter(date=form.today).only("pk").first(),
        "page": Paginator(history, 30).get_page(request.GET.get("seite")),
        "filters": HISTORY_FILTERS,
        "active_filter": active_filter,
    })


@login_required
@require_safe
def overview(request):
    form = LunchEntryForm(instance=LunchEntry(owner=request.user))
    form.initial["date"] = form.today
    return _render_overview(request, form)


@login_required
@require_POST
def create(request):
    form = LunchEntryForm(request.POST, instance=LunchEntry(owner=request.user))
    if form.save_if_valid():
        messages.success(request, "Mittagessen gespeichert.")
        return redirect("lunch:overview")
    return _render_overview(request, form)


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
def edit(request, pk):
    entry = get_object_or_404(LunchEntry, pk=pk, owner=request.user)
    form = LunchEntryForm(request.POST if request.method == "POST" else None, instance=entry)
    if request.method == "POST" and form.save_if_valid():
        messages.success(request, "Eintrag aktualisiert.")
        return redirect("lunch:overview")
    return render(request, "lunch/edit.html", {"form": form})
