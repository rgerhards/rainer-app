from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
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
DISH_SAVED_MESSAGE = "Mittagessen gespeichert. Das Gericht ist jetzt in „Meine Gerichte“ zu finden."


def _render_overview(request, form):
    entries = LunchEntry.objects.filter(owner=request.user)
    active_filter = request.GET.get("ansicht", "alle")
    if active_filter not in HISTORY_FILTERS:
        active_filter = "alle"
    if active_filter == "alle":
        history = entries.annotate(has_dish_photo=Q(dish__owner=request.user, dish__photo__isnull=False))
    else:
        history = repeated_meals(entries, active_filter)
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
    save_dish = request.POST.get("save_dish") == "1"
    if form.save_if_valid(save_dish=save_dish):
        messages.success(request, DISH_SAVED_MESSAGE if save_dish else "Mittagessen gespeichert.")
        return redirect("lunch:overview")
    return _render_overview(request, form)


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
def edit(request, pk):
    entry = get_object_or_404(LunchEntry, pk=pk, owner=request.user)
    form = LunchEntryForm(request.POST if request.method == "POST" else None, instance=entry)
    save_dish = request.POST.get("save_dish") == "1"
    if request.method == "POST" and form.save_if_valid(save_dish=save_dish):
        messages.success(request, DISH_SAVED_MESSAGE if save_dish else "Eintrag aktualisiert.")
        return redirect("lunch:overview")
    return render(request, "lunch/edit.html", {"form": form})
